# -*- coding: utf-8 -*-
"""QQ 聊天记录还原工具
=====================
把 QQChatExporter 导出的 JSON（及同目录的 resources/images 图片）还原成一个
可直接用浏览器打开的、QQ 风格的 HTML 聊天记录页。

用法一（图形界面，推荐）：
    双击「启动.bat」，或在命令行执行  python qqchat_restore.py

用法二（命令行）：
    python qqchat_restore.py <导出的.json> [-o 输出目录] [--no-compress] [--no-open]

依赖：Python 3.8+；Pillow（pip install pillow，可选——没装时不压缩图片，直接复制原图）。
"""
import argparse
import base64
import datetime
import hashlib
import html
import io
import json
import os
import re
import shutil
import sys
import threading
import urllib.request
import webbrowser

try:
    from PIL import Image
    HAVE_PIL = True
except Exception:  # Pillow 未安装时退化为“不压缩，直接复制原图”
    Image = None
    HAVE_PIL = False

TZ = datetime.timezone(datetime.timedelta(hours=8))
WEEKDAYS = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
EMOJI_CACHE = os.path.join(TOOL_DIR, "emoji_cache")

# 经典 QQ 表情（faceType 1/2）的官方图源；个别新表情（如 477 你懂的）官方已 404，用文字徽章兜底
FACE_URL = "https://qzonestyle.gtimg.cn/qzone/em/e{id}.gif"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

MAX_SIDE = 1600      # 压缩后图片最长边
WEBP_QUALITY = 82


# ============================================================ 路径与资源解析
def _resolve(base_dir, *candidates):
    """在 base_dir 下按候选相对路径找文件，返回绝对路径或 None。"""
    for c in candidates:
        if not c:
            continue
        c = str(c).replace("\\", "/")
        if os.path.isabs(c):
            if os.path.isfile(c):
                return c
            continue
        p = os.path.normpath(os.path.join(base_dir, c))
        if os.path.isfile(p):
            return p
    # 最后兜底：按文件名在 resources/images、images 下找
    for c in candidates:
        if not c:
            continue
        name = os.path.basename(str(c).replace("\\", "/"))
        for sub in ("resources/images", "images", "resources"):
            p = os.path.join(base_dir, sub, name)
            if os.path.isfile(p):
                return p
    return None


def _key_of(dd):
    """给图片元素/资源起一个稳定的键：优先 md5，其次文件名。"""
    md5 = (dd.get("md5") or "").strip().lower()
    if md5:
        return md5
    fn = dd.get("filename") or dd.get("fileName") or dd.get("localPath") or dd.get("url") or ""
    fn = os.path.basename(str(fn).replace("\\", "/"))
    return os.path.splitext(fn)[0].lower()


def _img_candidates(dd):
    return [dd.get("url"), dd.get("localPath"), dd.get("path"), dd.get("originUrl")]


# ============================================================ 图片/头像/表情
def convert_image(src, key, out_img_dir, compress, log=None):
    """把一张聊天图片转为适合网页的素材，返回文件名；失败返回 None。"""
    if not os.path.isfile(src):
        return None
    orig_ext = os.path.splitext(src)[1].lower() or ".jpg"

    def _copy(ext):
        name = key + ext
        shutil.copyfile(src, os.path.join(out_img_dir, name))
        return name

    if not compress or not HAVE_PIL:
        return _copy(orig_ext)

    try:
        im = Image.open(src)
        fmt = (im.format or "").upper()
    except Exception:
        return _copy(orig_ext)

    # 动图（GIF）原样保留
    if getattr(im, "is_animated", False) or fmt == "GIF":
        return _copy(".gif")
    # 小体积 PNG（截图、贴纸）原样保留
    try:
        if fmt == "PNG" and os.path.getsize(src) < 160 * 1024:
            return _copy(".png")
    except OSError:
        pass

    try:
        w, h = im.size
        scale = min(1.0, MAX_SIDE / float(max(w, h)))
        if scale < 1.0:
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
        name = key + ".webp"
        dst = os.path.join(out_img_dir, name)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            im.convert("RGBA").save(dst, "WEBP", quality=84, method=6)
        else:
            im.convert("RGB").save(dst, "WEBP", quality=WEBP_QUALITY, method=6)
        return name
    except Exception:
        return _copy(orig_ext)


def _download(url, dst, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if not data:
        return False
    with open(dst, "wb") as f:
        f.write(data)
    return True


def cache_emoji(name, url, log=None):
    """下载表情到本工具缓存目录，返回缓存文件路径；失败返回 None。"""
    if not url:
        return None
    os.makedirs(EMOJI_CACHE, exist_ok=True)
    dst = os.path.join(EMOJI_CACHE, name)
    if os.path.isfile(dst) and os.path.getsize(dst) > 0:
        return dst
    try:
        _download(url, dst)
        return dst if os.path.isfile(dst) and os.path.getsize(dst) > 0 else None
    except Exception:
        if os.path.isfile(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        return None


def make_default_avatar(path, seed_text, size=72):
    """没有头像数据时生成一个纯色圆形占位头像。"""
    palette = ["#6aa9f4", "#f2994a", "#9b8cff", "#4fc3a1", "#f47593", "#59b6d9", "#e0a13c"]
    color = palette[int(hashlib.md5(seed_text.encode("utf-8", "ignore")).hexdigest(), 16) % len(palette)]
    if HAVE_PIL:
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        from PIL import ImageDraw
        ImageDraw.Draw(im).ellipse((0, 0, size - 1, size - 1), fill=color)
        im.save(path, "PNG")
    else:
        # 极端情况（无 Pillow）：写一个 1x1 的 PNG 占位
        with open(path, "wb") as f:
            f.write(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="))


# ============================================================ 主流程
def restore(json_path, out_dir=None, compress=True, log=None):
    """核心入口：读取 json_path，生成 HTML。返回生成好的 html 绝对路径。"""
    log = log or (lambda *a: None)
    json_path = os.path.abspath(json_path)
    if not os.path.isfile(json_path):
        raise FileNotFoundError("找不到 JSON 文件：" + json_path)
    with open(json_path, "r", encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or "messages" not in d:
        raise ValueError("这不是 QQChatExporter 导出的聊天记录 JSON（缺少 messages 字段）。")

    base_dir = os.path.dirname(json_path)
    out_dir = os.path.abspath(out_dir) if out_dir else base_dir
    assets = os.path.join(out_dir, "assets")
    img_dir = os.path.join(assets, "images")
    ava_dir = os.path.join(assets, "avatars")
    emo_dir = os.path.join(assets, "emoji")
    for p in (out_dir, assets, img_dir, ava_dir, emo_dir):
        os.makedirs(p, exist_ok=True)

    chat = d.get("chatInfo") or {}
    msgs = list(d.get("messages") or [])
    msgs.sort(key=lambda m: m.get("timestamp") or 0)
    if not msgs:
        raise ValueError("导出文件中没有可还原的消息。")
    chat_name = chat.get("name") or "聊天对象"
    log(f"读取到 {len(msgs)} 条消息 · 聊天对象：{chat_name}")

    # ---------- 1. 图片 ----------
    reg = {}            # key -> 素材文件名（相对 assets/images）或 None（缺失）
    resources = []      # (src, key)
    for m in msgs:
        for e in (m.get("content", {}) or {}).get("elements", []) or []:
            if e.get("type") == "image":
                dd = e.get("data") or {}
                resources.append((dd, _key_of(dd)))
            elif e.get("type") == "reply":
                for pe in (e.get("data") or {}).get("previewElements") or []:
                    if pe.get("type") == "image":
                        resources.append((pe, _key_of(pe)))

    seen = set()
    uniq = []
    for dd, key in resources:
        if key in seen:
            continue
        seen.add(key)
        uniq.append((dd, key))

    missing = 0
    for dd, key in uniq:
        src = _resolve(base_dir, *_img_candidates(dd))
        if not src:
            reg[key] = None
            missing += 1
            continue
        fname = convert_image(src, key, img_dir, compress, log)
        reg[key] = fname
        if fname is None:
            missing += 1
    log(f"图片 {len(uniq)} 张已处理" + (f"（{missing} 张找不到原文件，页面会显示占位）" if missing else ""))

    # ---------- 2. 头像 ----------
    avatars_raw = d.get("avatars") or {}
    self_uid = chat.get("selfUid")
    self_uin = str(chat.get("selfUin") or "")
    peer_uid = chat.get("peerUid")
    peer_uin = str(chat.get("peerUin") or "")

    senders = []  # [(uid, uin, name)]
    s_seen = set()
    for m in msgs:
        s = m.get("sender") or {}
        uid = s.get("uid") or s.get("uin") or ""
        if uid in s_seen:
            continue
        s_seen.add(uid)
        senders.append((uid, str(s.get("uin") or ""), s.get("name") or s.get("nickname") or "对方"))

    def _is_self(m):
        s = m.get("sender") or {}
        if self_uid and s.get("uid") == self_uid:
            return True
        return bool(self_uin) and str(s.get("uin") or "") == self_uin

    avatar_file = {}  # sender uid -> 文件名（相对 assets/avatars）
    for uid, uin, name in senders:
        data_uri = avatars_raw.get(uin) or (chat.get("avatar") if (uid == peer_uid or uin == peer_uin) else "")
        fname = None
        if data_uri and isinstance(data_uri, str) and "," in data_uri:
            try:
                raw = base64.b64decode(data_uri.split(",", 1)[1])
                im = Image.open(io.BytesIO(raw)) if HAVE_PIL else None
                base = ("avatar_" + re.sub(r"[^0-9a-zA-Z_-]", "_", uin or uid))[:40]
                if HAVE_PIL:
                    if getattr(im, "is_animated", False):
                        im.seek(0)
                    fname = base + ".png"
                    im.convert("RGB").save(os.path.join(ava_dir, fname), "PNG", optimize=True)
                else:
                    ext = ".gif" if raw[:3] == b"GIF" else (".png" if raw[:4] == b"\x89PNG" else ".jpg")
                    fname = base + ext
                    with open(os.path.join(ava_dir, fname), "wb") as f:
                        f.write(raw)
            except Exception as exc:
                log(f"头像解析失败（{name}）：{exc}")
        if not fname:
            fname = "default_" + hashlib.md5((uid or name).encode("utf-8", "ignore")).hexdigest()[:8] + ".png"
            make_default_avatar(os.path.join(ava_dir, fname), uid or name)
        avatar_file[uid] = fname

    # ---------- 3. 表情 ----------
    face_map = {}   # face id -> 相对 html 的 src
    market_map = {}  # url -> 相对 html 的 src
    for m in msgs:
        for e in (m.get("content", {}) or {}).get("elements", []) or []:
            if e.get("type") == "face":
                fid = str((e.get("data") or {}).get("id") or "")
                if not fid or fid in face_map:
                    continue
                fname = f"e{fid}.gif"
                cached = cache_emoji(fname, FACE_URL.format(id=fid), log)
                if cached:
                    shutil.copyfile(cached, os.path.join(emo_dir, fname))
                    face_map[fid] = "assets/emoji/" + fname
                else:
                    face_map[fid] = None
            elif e.get("type") == "market_face":
                dd = e.get("data") or {}
                url = dd.get("url") or dd.get("fallbackUrl") or ""
                if not url or url in market_map:
                    continue
                ext = ".gif" if ".gif" in url.lower() else ".png"
                key = dd.get("emojiId") or hashlib.md5(url.encode()).hexdigest()[:12]
                fname = "market_" + re.sub(r"[^0-9a-zA-Z_-]", "_", str(key))[:24] + ext
                cached = cache_emoji(fname, url, log)
                if cached:
                    shutil.copyfile(cached, os.path.join(emo_dir, fname))
                    market_map[url] = "assets/emoji/" + fname
                else:
                    market_map[url] = None
    log(f"表情已准备：经典表情 {sum(1 for v in face_map.values() if v)} 个，大表情 {sum(1 for v in market_map.values() if v)} 个")

    # ---------- 4. 生成 HTML ----------
    page = _build_html(d, msgs, reg, avatar_file, face_map, market_map, _is_self)
    safe_name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", chat_name).strip(" .") or "聊天记录"
    safe_name = safe_name[:40]
    out_html = os.path.join(out_dir, f"聊天记录-{safe_name}.html")
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(page)
    log("已生成：" + out_html)
    return out_html


# ============================================================ HTML 生成
def _fmt_ts(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, TZ)


def _build_html(d, msgs, reg, avatar_file, face_map, market_map, is_self_fn):
    chat = d.get("chatInfo") or {}
    chat_name = chat.get("name") or "聊天对象"

    img_count = sum(1 for m in msgs for e in (m.get("content", {}) or {}).get("elements", []) or [] if e.get("type") == "image")
    t_start, t_end = _fmt_ts(msgs[0]["timestamp"]), _fmt_ts(msgs[-1]["timestamp"])

    days = []
    for m in msgs:
        key = _fmt_ts(m["timestamp"]).strftime("%Y-%m-%d")
        if not days or days[-1]["key"] != key:
            days.append({"key": key, "count": 0})
        days[-1]["count"] += 1
    day_index = {x["key"]: i for i, x in enumerate(days)}

    out = []
    prev_ts = None
    cur_day = None
    for m in msgs:
        ts_ms = m.get("timestamp") or 0
        dt = _fmt_ts(ts_ms)
        day_key = dt.strftime("%Y-%m-%d")

        if day_key != cur_day:
            cur_day = day_key
            idx = day_index[day_key]
            label = f"{dt.year}年{dt.month}月{dt.day}日 {WEEKDAYS[dt.weekday()]}"
            out.append(f'<div class="date" id="day-{idx}" data-day="{day_key}"><span>{label}</span></div>')
            prev_ts = None

        if m.get("type") == "system":
            txt = html.escape(m.get("content", {}).get("text", "") or "")
            out.append(f'<div class="sys"><span>{txt}</span></div>')
            prev_ts = ts_ms
            continue

        if prev_ts is not None and ts_ms - prev_ts > 5 * 60 * 1000:
            out.append(f'<div class="time">{dt.strftime("%H:%M")}</div>')
        prev_ts = ts_ms

        is_self = is_self_fn(m)
        side = "right" if is_self else "left"
        sender = (m.get("sender") or {}).get("name") or (m.get("sender") or {}).get("nickname") or "对方"
        sender_uid = (m.get("sender") or {}).get("uid") or ""
        elements = (m.get("content", {}) or {}).get("elements", []) or []

        parts = []
        plain = []
        has_text = False
        has_reply = False
        meaningful = 0

        for e in elements:
            et = e.get("type")
            dd = e.get("data") or {}
            if et == "reply":
                has_reply = True
                meaningful += 1
                q_who = dd.get("senderName") or ""
                q_txt = dd.get("content") or ""
                thumb = ""
                texts = []
                for pe in dd.get("previewElements") or []:
                    if pe.get("type") == "image":
                        pmd5 = _key_of(pe)
                        pf = reg.get(pmd5)
                        if pf:
                            thumb = f'<img class="qthumb" src="assets/images/{pf}" alt="">'
                    elif pe.get("type") == "text":
                        texts.append(pe.get("text") or "")
                q_text = "".join(texts).strip() or ("" if thumb else q_txt.strip())
                if q_text.startswith("[图片]") and thumb:
                    q_text = q_text[3:].strip()
                plain.append(f"回复 {q_who} {q_txt}")
                parts.append(
                    '<div class="quote"><span class="qname">' + html.escape(q_who) + "：</span>"
                    + thumb + '<span class="qtext">' + html.escape(q_text or q_txt) + "</span></div>"
                )
            elif et == "text":
                t = dd.get("text", "") or ""
                if t.strip():
                    has_text = True
                    meaningful += 1
                plain.append(t)
                parts.append('<span class="txt">' + html.escape(t) + "</span>")
            elif et == "image":
                meaningful += 1
                key = _key_of(dd)
                fname = reg.get(key)
                plain.append("图片")
                sub = html.escape(dd.get("subType") or "photo")
                if fname:
                    w = dd.get("width") or 0
                    h = dd.get("height") or 0
                    parts.append(
                        f'<img class="pic" src="assets/images/{fname}" width="{w}" height="{h}" '
                        f'data-sub="{sub}" loading="lazy" decoding="async" alt="图片">'
                    )
                else:
                    parts.append('<span class="pic-missing">图片（原文件缺失）</span>')
            elif et == "face":
                meaningful += 1
                name = (dd.get("name") or "").lstrip("/")
                fid = str(dd.get("id") or "")
                plain.append(f"[{name}]")
                src = face_map.get(fid)
                if src:
                    parts.append(f'<img class="emoji" src="{src}" alt="[{html.escape(name)}]" title="{html.escape(name)}">')
                else:
                    parts.append(f'<span class="emoji-chip">{html.escape(name)}</span>')
            elif et == "market_face":
                meaningful += 1
                name = (dd.get("name") or "").strip("[]")
                plain.append(f"[{name}]")
                url = dd.get("url") or dd.get("fallbackUrl") or ""
                src = market_map.get(url)
                if src:
                    parts.append(f'<img class="emoji market" src="{src}" alt="[{html.escape(name)}]" title="{html.escape(name)}">')
                else:
                    parts.append(f'<span class="emoji-chip">{html.escape(name)}</span>')

        if meaningful == 0:
            continue

        only_media = (not has_text) and (not has_reply) and all(
            e.get("type") in ("image", "face", "market_face") for e in elements
        )
        bubble_cls = "bubble media" if only_media else "bubble"
        who_html = "" if is_self else f'<div class="who">{html.escape(sender)}</div>'
        avatar = avatar_file.get(sender_uid) or avatar_file.get("")
        if not avatar:
            # 理论上不会发生；兜底取第一个头像
            avatar = next(iter(avatar_file.values()), "")
        data_text = html.escape(" ".join(p for p in plain if p).strip(), quote=True)
        meta = html.escape(f"{sender} · {dt.strftime('%m-%d %H:%M')}", quote=True)
        ava_src = f"assets/avatars/{avatar}" if avatar else ""

        out.append(
            f'<div class="row {side}" data-text="{data_text}" data-meta="{meta}">'
            f'<img class="avatar" src="{ava_src}" alt="">'
            f'<div class="col">{who_html}<div class="{bubble_cls}">{"".join(parts)}</div></div>'
            f"</div>"
        )

    days_nav = "".join(
        f'<a href="#day-{i}" title="{x["key"]} 共 {x["count"]} 条">{x["key"][5:].replace("-", ".")}</a>'
        for i, x in enumerate(days)
    )
    span = f"{t_start.year}.{t_start.month:02d}.{t_start.day:02d}"
    if t_start.date() != t_end.date():
        span += f" – {t_end.month:02d}.{t_end.day:02d}"
    subtitle = f"{len(msgs)} 条消息 · {img_count} 张图片 · {span}"
    foot = ("由 QQ 聊天记录导出文件还原 · 共 %d 条 · %s 至 %s"
            % (len(msgs), t_start.strftime("%Y-%m-%d %H:%M"), t_end.strftime("%Y-%m-%d %H:%M")))

    # 顶栏头像：取对方（非自己）最先出现的头像；纯自己单向记录则用第一个
    non_self_avatar = ""
    for m in msgs:
        if not is_self_fn(m):
            uid = (m.get("sender") or {}).get("uid") or ""
            non_self_avatar = avatar_file.get(uid) or ""
            if non_self_avatar:
                break
    peer_avatar = non_self_avatar or next(iter(avatar_file.values()), "")

    return _PAGE_TPL \
        .replace("__TITLE__", html.escape(f"聊天记录 · {chat_name}")) \
        .replace("__PEER_AVATAR__", f"assets/avatars/{peer_avatar}" if peer_avatar else "") \
        .replace("__PEER__", html.escape(chat_name)) \
        .replace("__SUBTITLE__", html.escape(subtitle)) \
        .replace("__DAYS__", days_nav) \
        .replace("__FOOT__", html.escape(foot)) \
        .replace("__BODY__", "\n".join(out))


_PAGE_TPL = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>__TITLE__</title>
<link rel="preconnect" href="https://miaoda.feishu.cn">
<link rel="stylesheet" href="https://miaoda.feishu.cn/fonts/css2?family=Noto+Sans+SC:wght@400;500;700&display=swap">
<style>
:root{
  --blue:#0f8ef2; --blue-2:#1aa3ff; --ink:#1c2330; --sub:#7b8496; --line:rgba(20,40,80,.08);
  --bg:#eef2f9; --panel:#f5f7fb; --card:#ffffff;
  --shadow:0 1px 2px rgba(16,24,40,.06), 0 2px 8px rgba(16,24,40,.04);
  --header-h:66px;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0; color:var(--ink); font-family:"Noto Sans SC",-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",sans-serif;
  font-size:15.5px; line-height:1.55; -webkit-font-smoothing:antialiased;
  background:
    radial-gradient(900px 500px at 12% -10%, #dcebff 0%, rgba(220,235,255,0) 60%),
    radial-gradient(800px 520px at 100% 0%, #e9e2ff 0%, rgba(233,226,255,0) 55%),
    linear-gradient(180deg,#eef2fa 0%,#e9eef7 100%);
  background-attachment:fixed;
}
.app{
  max-width:880px; margin:0 auto; min-height:100vh; background:var(--panel);
  box-shadow:0 0 0 1px rgba(20,40,80,.06), 0 20px 60px rgba(30,50,90,.10);
  display:flex; flex-direction:column; position:relative;
}
/* ---------- 顶栏 ---------- */
.topbar{
  position:sticky; top:0; z-index:30; height:var(--header-h);
  display:flex; align-items:center; gap:12px; padding:0 14px 0 10px;
  background:rgba(255,255,255,.86); backdrop-filter:saturate(1.4) blur(14px); -webkit-backdrop-filter:saturate(1.4) blur(14px);
  border-bottom:1px solid var(--line);
}
.back{width:34px; height:34px; border-radius:50%; display:grid; place-items:center; color:#4a5568; text-decoration:none; flex:none;}
.back:hover{background:rgba(20,40,80,.06)}
.peer-avatar{width:40px; height:40px; border-radius:50%; object-fit:cover; flex:none; box-shadow:0 0 0 1px rgba(20,40,80,.08);}
.peer-info{min-width:0; flex:1 1 auto;}
.peer-name{font-weight:700; font-size:16.5px; display:flex; align-items:center; gap:8px; white-space:nowrap; overflow:hidden;}
.tag{font-weight:500; font-size:11px; color:#0a7bd6; background:rgba(15,142,242,.10); border:1px solid rgba(15,142,242,.18); padding:1px 7px; border-radius:999px; flex:none;}
.peer-sub{font-size:12px; color:var(--sub); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; margin-top:1px;}
.tools{display:flex; align-items:center; gap:8px; flex:none;}
.search{position:relative; display:flex; align-items:center;}
.search svg{position:absolute; left:9px; width:15px; height:15px; color:#9aa4b5; pointer-events:none;}
.search input{
  width:190px; height:34px; border-radius:999px; border:1px solid rgba(20,40,80,.12); background:#f1f4f9;
  padding:0 66px 0 29px; font:inherit; font-size:13px; color:var(--ink); outline:none; transition:.18s;
}
.search input:focus{background:#fff; border-color:rgba(15,142,242,.55); box-shadow:0 0 0 3px rgba(15,142,242,.12); width:220px;}
.search input::-webkit-search-cancel-button{display:none}
.hits{position:absolute; right:9px; font-size:11.5px; color:#0a7bd6; background:rgba(15,142,242,.10); padding:1px 7px; border-radius:999px; pointer-events:none; white-space:nowrap;}
.hits:empty{display:none}
.days{display:flex; gap:4px;}
.days a{
  font-size:12px; color:#3b4658; text-decoration:none; padding:5px 9px; border-radius:8px; border:1px solid rgba(20,40,80,.10); background:#fff; white-space:nowrap;
}
.days a:hover{color:#0a7bd6; border-color:rgba(15,142,242,.4); background:#f3f9ff;}
/* ---------- 聊天区 ---------- */
.chat{padding:10px 0 26px; flex:1 1 auto;}
.date{display:flex; align-items:center; justify-content:center; margin:18px 0 6px; scroll-margin-top:calc(var(--header-h) + 8px);}
.date span{font-size:12px; color:#6b768a; background:rgba(20,40,80,.06); padding:3px 12px; border-radius:999px; letter-spacing:.2px;}
.time{text-align:center; font-size:11.5px; color:#98a2b3; margin:10px 0 2px; letter-spacing:.4px;}
.sys{text-align:center; margin:9px 16px;}
.sys span{font-size:12px; color:#8a93a6; background:rgba(20,40,80,.05); padding:2px 10px; border-radius:999px;}
.row{display:flex; align-items:flex-start; gap:10px; padding:4px 16px; transition:opacity .2s ease, filter .2s ease;}
.row.right{flex-direction:row-reverse;}
.avatar{width:38px; height:38px; border-radius:50%; object-fit:cover; flex:none; margin-top:18px; box-shadow:0 0 0 1px rgba(20,40,80,.08);}
.row.right .avatar{margin-top:2px;}
.col{display:flex; flex-direction:column; min-width:0; max-width:calc(100% - 86px);}
.row.right .col{align-items:flex-end;}
.who{font-size:12px; color:var(--sub); margin:0 2px 3px 4px;}
.bubble{
  position:relative; padding:9px 13px; border-radius:4px 14px 14px 14px;
  background:var(--card); border:1px solid rgba(20,40,80,.06); box-shadow:var(--shadow);
  max-width:100%; word-break:break-word; overflow-wrap:anywhere; overflow:hidden;
}
.row.right .bubble{
  border-radius:14px 4px 14px 14px; color:#fff; border-color:transparent;
  background:linear-gradient(180deg,var(--blue-2),var(--blue));
  box-shadow:0 2px 8px rgba(15,142,242,.28);
}
.bubble.media{background:transparent; border:none; box-shadow:none; padding:0; border-radius:0;}
.txt{white-space:pre-wrap;}
/* 引用 */
.quote{
  display:block; font-size:12.5px; line-height:1.45; color:#6b768a; border-left:3px solid #bfc8d8;
  background:#f3f5f9; padding:4px 8px; border-radius:4px; margin:0 0 7px; max-width:100%;
}
.row.right .quote{color:rgba(255,255,255,.86); border-left-color:rgba(255,255,255,.6); background:rgba(255,255,255,.16);}
.qname{font-weight:500;}
.qtext{white-space:pre-wrap;}
.qthumb{width:30px; height:30px; object-fit:cover; border-radius:4px; vertical-align:middle; margin-right:6px; border:1px solid rgba(20,40,80,.08);}
/* 图片 */
.pic{
  display:inline-block; vertical-align:top; width:auto; height:auto;
  max-width:min(218px, 58vw); max-height:300px; border-radius:10px; cursor:zoom-in;
  background:#e8ecf3; box-shadow:var(--shadow); border:1px solid rgba(20,40,80,.06);
}
.bubble.media .pic{border-radius:8px;}
.bubble.media .pic + .pic{margin-left:5px;}
.pic[data-sub="sticker"]{max-width:min(170px,46vw); max-height:220px; background:transparent; box-shadow:none; border:none;}
.pic-missing{display:inline-block; font-size:12px; color:#8a93a6; background:#e9edf4; border:1px dashed #b8c2d3; border-radius:8px; padding:10px 14px;}
.emoji{display:inline-block; width:22px; height:22px; vertical-align:-4px; margin:0 1px;}
.emoji.market{width:44px; height:44px; vertical-align:-10px;}
.emoji-chip{
  display:inline-block; font-size:12px; padding:0 6px; border-radius:6px; vertical-align:1px; margin:0 1px;
  background:rgba(15,142,242,.10); color:#0a7bd6; border:1px solid rgba(15,142,242,.22);
}
.row.right .emoji-chip{background:rgba(255,255,255,.2); color:#fff; border-color:rgba(255,255,255,.35);}
/* 搜索态 */
body.searching .row{opacity:.16; filter:grayscale(.7);}
body.searching .row.hit{opacity:1; filter:none; background:linear-gradient(90deg,rgba(255,214,102,.28),rgba(255,214,102,.08)); border-radius:10px;}
body.searching .sys, body.searching .time{opacity:.35;}
/* 页脚 */
.foot{padding:14px 16px 30px; text-align:center; font-size:11.5px; color:#98a2b3; line-height:1.7;}
/* 回到顶部/底部 */
.float{position:fixed; right:22px; bottom:26px; display:flex; flex-direction:column; gap:8px; z-index:40;}
.float button{
  width:38px; height:38px; border-radius:50%; border:1px solid rgba(20,40,80,.10); background:rgba(255,255,255,.92);
  color:#4a5568; cursor:pointer; box-shadow:0 4px 14px rgba(30,50,90,.14); font-size:16px; display:grid; place-items:center;
  opacity:0; pointer-events:none; transform:translateY(6px); transition:.2s;
}
.float.show button{opacity:1; pointer-events:auto; transform:none;}
.float button:hover{color:#0a7bd6; border-color:rgba(15,142,242,.4);}
/* 灯箱 */
.lightbox{
  position:fixed; inset:0; z-index:100; background:rgba(8,11,20,.9); display:flex; align-items:center; justify-content:center;
  opacity:0; visibility:hidden; transition:opacity .18s ease; padding:28px; cursor:zoom-out;
}
.lightbox.open{opacity:1; visibility:visible;}
.lightbox img{max-width:min(96vw,1200px); max-height:88vh; object-fit:contain; border-radius:8px; box-shadow:0 20px 70px rgba(0,0,0,.55); cursor:default;}
.lightbox .cap{position:absolute; left:0; right:0; bottom:14px; text-align:center; color:rgba(255,255,255,.72); font-size:12.5px;}
.lightbox .x{position:absolute; top:14px; right:18px; color:rgba(255,255,255,.8); font-size:26px; line-height:1; cursor:pointer; padding:6px;}
@media (max-width:720px){
  .days{display:none;}
  .search input{width:130px; padding-right:58px;}
  .search input:focus{width:150px;}
  .row{padding:4px 10px;}
  .avatar{width:34px; height:34px;}
  .col{max-width:calc(100% - 66px);}
  .bubble{font-size:15px;}
  .float{right:12px; bottom:18px;}
}
@media (max-width:520px){
  .peer-sub{display:none;}
  .search input{width:128px;}
  .tag{display:none;}
}
</style>
</head>
<body>
<div class="app" id="top">
  <header class="topbar">
    <a class="back" href="#top" aria-label="顶部">
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>
    </a>
    <img class="peer-avatar" src="__PEER_AVATAR__" alt="__PEER__">
    <div class="peer-info">
      <div class="peer-name">__PEER__<span class="tag">聊天记录还原</span></div>
      <div class="peer-sub">__SUBTITLE__</div>
    </div>
    <div class="tools">
      <div class="search">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <input id="search" type="search" placeholder="搜索聊天内容" autocomplete="off" spellcheck="false">
        <span class="hits" id="hits"></span>
      </div>
      <nav class="days" aria-label="日期导航">__DAYS__</nav>
    </div>
  </header>

  <main class="chat" id="chat">
__BODY__
  </main>

  <footer class="foot">__FOOT__</footer>
</div>

<div class="float" id="float">
  <button id="to-top" title="回到顶部" aria-label="回到顶部">↑</button>
  <button id="to-bottom" title="到底部" aria-label="到底部">↓</button>
</div>

<div class="lightbox" id="lightbox" aria-hidden="true">
  <span class="x" id="lightbox-x">×</span>
  <img id="lightbox-img" src="__PEER_AVATAR__" alt="">
  <div class="cap" id="lightbox-cap"></div>
</div>

<script>
(function(){
  // ---------- 图片灯箱 ----------
  var lb = document.getElementById('lightbox');
  var lbImg = document.getElementById('lightbox-img');
  var lbCap = document.getElementById('lightbox-cap');
  function openLb(src, cap){
    lbImg.src = src; lbCap.textContent = cap || '';
    lb.classList.add('open'); lb.setAttribute('aria-hidden','false');
    document.body.style.overflow = 'hidden';
  }
  function closeLb(){
    lb.classList.remove('open'); lb.setAttribute('aria-hidden','true');
    document.body.style.overflow = '';
  }
  document.getElementById('chat').addEventListener('click', function(ev){
    var t = ev.target;
    if (t && t.classList && t.classList.contains('pic')){
      var row = t.closest('.row');
      openLb(t.getAttribute('src'), row ? row.getAttribute('data-meta') : '');
    }
  });
  lb.addEventListener('click', function(ev){ if (ev.target !== lbImg) closeLb(); });
  document.getElementById('lightbox-x').addEventListener('click', closeLb);

  // ---------- 搜索 ----------
  var input = document.getElementById('search');
  var hits = document.getElementById('hits');
  var rows = Array.prototype.slice.call(document.querySelectorAll('.row'));
  var firstHit = null;
  function applySearch(){
    var q = input.value.trim().toLowerCase();
    firstHit = null;
    if (!q){
      document.body.classList.remove('searching');
      rows.forEach(function(r){ r.classList.remove('hit'); });
      hits.textContent = '';
      return;
    }
    var n = 0;
    rows.forEach(function(r){
      var txt = (r.getAttribute('data-text') || '').toLowerCase();
      var hit = txt.indexOf(q) !== -1;
      r.classList.toggle('hit', hit);
      if (hit){ n++; if (!firstHit) firstHit = r; }
    });
    document.body.classList.add('searching');
    hits.textContent = n ? ('命中 ' + n + ' 条') : '无匹配';
  }
  input.addEventListener('input', applySearch);
  input.addEventListener('keydown', function(ev){
    if (ev.key === 'Enter' && firstHit){ firstHit.scrollIntoView({behavior:'smooth', block:'center'}); }
    if (ev.key === 'Escape'){ input.value = ''; applySearch(); input.blur(); }
  });
  document.addEventListener('keydown', function(ev){
    if (ev.key === 'Escape'){
      if (lb.classList.contains('open')) closeLb();
    }
  });

  // ---------- 浮动按钮 ----------
  var floatBox = document.getElementById('float');
  function onScroll(){ floatBox.classList.toggle('show', window.scrollY > 500); }
  window.addEventListener('scroll', onScroll, {passive:true});
  onScroll();
  document.getElementById('to-top').addEventListener('click', function(){ window.scrollTo({top:0, behavior:'smooth'}); });
  document.getElementById('to-bottom').addEventListener('click', function(){
    var el = document.querySelector('.foot');
    if (el) el.scrollIntoView({behavior:'smooth', block:'end'});
  });
})();
</script>
</body>
</html>
"""


# ============================================================ 命令行
def _cli_run(json_path, out_dir, compress, open_browser, result_file=None):
    print("QQ 聊天记录还原工具")
    print("输入：", json_path)
    out = restore(json_path, out_dir, compress, log=print)
    if result_file:
        with open(result_file, "w", encoding="utf-8") as f:
            f.write(out)
    print("完成 ✔")
    if open_browser:
        try:
            webbrowser.open("file:///" + out.replace("\\", "/"))
        except Exception:
            pass
    return out


# ============================================================ 图形界面
def launch_gui(initial_json=None):
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        sys.stderr.write("无法创建图形界面（当前 Python 缺少 Tcl/Tk 运行库）：%s\n" % exc)
        sys.stderr.write("请改用命令行：python qqchat_restore.py <导出的.json>\n")
        raise SystemExit(2)

    root.title("QQ 聊天记录还原工具")
    root.geometry("700x560")
    root.minsize(640, 500)
    root.configure(bg="#f5f7fb")

    try:
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f5f7fb")
        style.configure("TLabel", background="#f5f7fb", foreground="#1c2330", font=("Microsoft YaHei UI", 10))
        style.configure("Muted.TLabel", background="#f5f7fb", foreground="#7b8496", font=("Microsoft YaHei UI", 9))
        style.configure("Title.TLabel", background="#f5f7fb", foreground="#111827", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("TCheckbutton", background="#f5f7fb", font=("Microsoft YaHei UI", 10))
        style.configure("Accent.TButton", font=("Microsoft YaHei UI", 10, "bold"), padding=(18, 8))
    except Exception:
        pass

    frm = ttk.Frame(root, padding=(20, 16, 20, 12))
    frm.pack(fill="both", expand=True)

    ttk.Label(frm, text="QQ 聊天记录还原", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frm, text="导入 QQChatExporter 导出的 JSON，生成像 QQ 一样的聊天记录网页（HTML + assets 素材目录）",
              style="Muted.TLabel", wraplength=640, justify="left").pack(anchor="w", pady=(2, 12))

    # --- 文件选择区 ---
    grid = ttk.Frame(frm)
    grid.pack(fill="x")
    json_var = tk.StringVar(value=initial_json or "")
    out_var = tk.StringVar(value="")
    compress_var = tk.BooleanVar(value=True)
    status_var = tk.StringVar(value="请选择导出的 JSON 文件")

    ttk.Label(grid, text="聊天记录 JSON").grid(row=0, column=0, sticky="w", pady=4)
    e1 = ttk.Entry(grid, textvariable=json_var, font=("Microsoft YaHei UI", 10))
    e1.grid(row=0, column=1, sticky="ew", padx=(10, 8), pady=4)
    ttk.Button(grid, text="选择文件…", width=10, command=lambda: pick_json(False)).grid(row=0, column=2, pady=4)

    ttk.Label(grid, text="输出目录").grid(row=1, column=0, sticky="w", pady=4)
    e2 = ttk.Entry(grid, textvariable=out_var, font=("Microsoft YaHei UI", 10))
    e2.grid(row=1, column=1, sticky="ew", padx=(10, 8), pady=4)
    ttk.Button(grid, text="选择文件夹…", width=10, command=lambda: pick_json(True)).grid(row=1, column=2, pady=4)
    grid.columnconfigure(1, weight=1)

    ttk.Checkbutton(frm, text="压缩图片为 WebP（推荐，网页加载更快；小贴纸、动图保持原样）",
                    variable=compress_var).pack(anchor="w", pady=(8, 0))
    ttk.Label(frm, text="不勾选则直接复制原始图片，输出目录体积会比较大。", style="Muted.TLabel").pack(anchor="w", padx=(24, 0))

    # --- 操作区 ---
    bar = ttk.Frame(frm)
    bar.pack(fill="x", pady=(12, 6))
    btn = ttk.Button(bar, text="生成聊天记录", style="Accent.TButton", command=lambda: start())
    btn.pack(side="left")
    prog = ttk.Progressbar(bar, mode="indeterminate", length=220)
    prog.pack(side="left", padx=(14, 0))
    ttk.Label(bar, textvariable=status_var, style="Muted.TLabel").pack(side="left", padx=(12, 0))

    # --- 日志区 ---
    logbox = tk.Text(frm, height=9, bg="#ffffff", fg="#334155", font=("Microsoft YaHei UI", 9),
                     relief="flat", highlightthickness=1, highlightbackground="#dbe2ec", wrap="word")
    logbox.pack(fill="both", expand=True, pady=(6, 0))
    logbox.configure(state="disabled")

    # 工作线程只往队列里投递事件，界面更新全部在主线程完成（tkinter 的线程安全做法）
    events = queue.Queue()

    def put_log(msg):
        events.put(("log", str(msg)))

    def append_log(text):
        logbox.configure(state="normal")
        logbox.insert("end", text + "\n")
        logbox.see("end")
        logbox.configure(state="disabled")

    def drain():
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "log":
                    append_log(payload)
                elif kind == "done":
                    prog.stop()
                    btn.configure(state="normal")
                    status_var.set("生成完成")
                    if messagebox.askyesno("生成成功", "聊天记录已生成：\n\n" + payload + "\n\n现在用浏览器打开吗？"):
                        try:
                            webbrowser.open("file:///" + payload.replace("\\", "/"))
                        except Exception:
                            pass
                elif kind == "fail":
                    prog.stop()
                    btn.configure(state="normal")
                    status_var.set("生成失败")
                    append_log("失败：" + payload)
                    messagebox.showerror("生成失败", payload)
        except queue.Empty:
            pass
        root.after(80, drain)

    root.after(80, drain)

    def pick_json(is_dir):
        if is_dir:
            p = filedialog.askdirectory(title="选择输出目录")
            if p:
                out_var.set(p)
        else:
            p = filedialog.askopenfilename(title="选择 QQChatExporter 导出的 JSON",
                                           filetypes=[("QQChatExporter 导出文件", "*.json"), ("所有文件", "*.*")])
            if p:
                json_var.set(p)
                if not out_var.get().strip():
                    out_var.set(os.path.dirname(p))
                status_var.set("已选择文件，点击「生成聊天记录」")

    def start():
        src = json_var.get().strip().strip('"')
        out = out_var.get().strip().strip('"')
        if not src or not os.path.isfile(src):
            messagebox.showwarning("提示", "请先选择有效的 JSON 文件。")
            return
        if not out:
            out = os.path.dirname(src)
            out_var.set(out)
        btn.configure(state="disabled")
        prog.start(12)
        status_var.set("正在生成，请稍候…")
        append_log("开始处理：" + src)
        if not HAVE_PIL:
            append_log("提示：当前 Python 未安装 Pillow，图片将不压缩、直接复制原图（可选执行 pip install pillow 开启压缩）。")
        compress = bool(compress_var.get())

        def work():
            try:
                res = restore(src, out, compress, log=put_log)
            except Exception as exc:
                events.put(("fail", str(exc)))
                return
            events.put(("done", res))

        threading.Thread(target=work, daemon=True).start()

    if initial_json and os.path.isfile(initial_json):
        out_var.set(os.path.dirname(os.path.abspath(initial_json)))
    root.mainloop()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    if argv and not argv[0].startswith("-"):
        ap = argparse.ArgumentParser(description="把 QQChatExporter 导出的 JSON 还原为 QQ 风格 HTML 聊天记录")
        ap.add_argument("input", help="QQChatExporter 导出的 .json 文件")
        ap.add_argument("-o", "--output", default=None, help="输出目录（默认与 JSON 同目录）")
        ap.add_argument("--no-compress", action="store_true", help="不压缩图片，直接复制原图")
        ap.add_argument("--no-open", action="store_true", help="生成后不自动打开浏览器")
        ap.add_argument("--result-file", default=None, help=argparse.SUPPRESS)
        args = ap.parse_args(argv)
        try:
            _cli_run(args.input, args.output, not args.no_compress, not args.no_open, args.result_file)
        except Exception as exc:
            print("失败：", exc)
            sys.exit(1)
        return
    # 图形界面
    launch_gui(None)


if __name__ == "__main__":
    main()