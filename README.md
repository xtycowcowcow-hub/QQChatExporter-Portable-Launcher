# QQ Chat Exporter 便携启动器

一个面向普通 Windows 用户的第三方工具：在本机自动组装 QQ Chat Exporter（QCE）与 NapCat 的 Node 运行布局，提供登录／导出页面入口、集中保存导出文件、JSON 聊天记录还原，以及明确的“退出程序”按钮。

**这不是腾讯、NapCat 或 QQ Chat Exporter 官方产品。核心导出功能来自上游 QCE；还原功能把 QCE 导出的 JSON 转换为可搜索的 QQ 风格 HTML。**

## 为什么有这个工具

QCE `v6.4.4` 的 Windows 一键安装器发布流程曾错误地打入旧 Shell 组件（上游 Issue `#752`），导致部分新版 QQ 在启动时提示“文件已损坏”。本项目只提取 QCE 官方包中的插件、服务端和前端，搭配 NapCat Node 布局及使用者本机的 QQ 运行库，不经过旧 Shell 注入方式。

即使官方安装器后续修复，本工具仍可用于需要便携目录、集中保存导出文件、JSON 网页还原和一键停止后台服务的场景。

## 使用者怎么用

系统要求：Windows 10／11 x64、本机已安装并能正常运行新版 QQNT、首次组装时联网。**不需要自行安装 Python、Kimi、NuGet 或其他开发环境。**

1. 完整解压发布 ZIP。
2. 双击 `首次使用-生成便携版.cmd`。
3. 脚本会下载固定版本组件、核对 SHA-256、匹配本机 QQ 运行库，并在当前目录生成 `QQChatExporter` 文件夹。
4. 生成后会出现“QQChatExporter 控制台”。按打开的 NapCat 页面提示登录自己的 QQ，再自行选择聊天导出。
5. 以后直接运行 `QQChatExporter\QQChatExporter.exe`，不必重复组装。

### 把 JSON 还原成聊天网页

1. 在 QCE 导出时选择 **JSON** 格式，并包含需要的图片资源。
2. 点击控制台中的 **“聊天记录还原（选择导出的 JSON）”**。
3. 选择 JSON 和输出目录，点击“生成聊天记录”。
4. 生成后点击“打开生成页面”，即可查看气泡、头像、图片、表情和引用回复，并搜索聊天内容。

HTML 文件必须与旁边的 `assets` 素材目录一起保留和移动。图片压缩由随程序组装的独立 Python 与 Pillow 运行环境完成，不修改系统 Python。

退出时点击红色 **“退出程序”**，或关闭控制窗口。两种方式都会停止本工具的后台服务和还原进程；仅关闭浏览器页面不会停止。

> 便携版后台登录可能占用电脑端 QQ 会话。需要回到平时的桌面 QQ 时，先退出本工具。请勿同时运行其他 QCE／NapCat 实例，默认端口为 `6099` 和 `40653`。

## 发布包边界

仓库及发布 ZIP 只包含：

- 原创 C# 启动器、还原窗口及对应源码；
- JSON 还原 Python 源码和少量表情缓存；
- 自动组装脚本、构建脚本、使用说明和许可证；
- 发布前验证脚本。

不包含 QCE、NapCat、QQ、Node.js、Python、Pillow 等第三方二进制，不包含修改版 NapCat，也不包含任何 QQ 号、令牌、二维码、聊天数据库、导出记录或运行日志。

首次组装时，脚本从以下固定地址下载并核对 SHA-256；镜像仅承担传输，校验值对应官方原始归档：

- QCE 官方 Release `v6.4.4`：`NapCat-QCE-Windows-x64-v6.4.4.zip`
- QCE 官方构建脚本指定的 NapCat 归档仓库 `v4.18.42`：`NapCat.Shell.Windows.Node.zip`
- Python 官方 `3.12.10` Windows x64 embeddable ZIP（npmmirror 镜像）
- Pillow 官方 PyPI `11.3.0` CPython 3.12 Windows x64 wheel（清华 PyPI 镜像）

QQ 运行库只从使用者自己安装的 QQNT 目录读取并复制到本机生成的便携目录，不上传到本仓库。原始 QQ 安装目录不会被修改。

## 隐私与安全边界

- 启动器只访问 `127.0.0.1` 上的 NapCat／QCE 页面和 API，不调用消息或导出 API。
- 组装脚本的对外网络连接仅用于下载上述四个固定组件。
- 本工具不会自动登录、自动选择聊天或自动导出，也没有统计、广告和远程更新功能。
- 还原过程只读取使用者选择的本地 JSON 与图片；缺少表情缓存时会从对应表情 URL 下载图片，生成的 HTML 还会尝试加载在线字体，断网时均可降级，不上传聊天内容。
- QCE、NapCat 和 QQ 自身的网络行为及数据处理方式，分别以各项目说明为准。
- 只导出你有权处理的内容，并注意聊天对象的隐私。

## 从源码构建启动器

Windows 自带 .NET Framework 4.x 即可：

```bat
build.cmd
```

输出为 `dist\QQChatExporter.exe` 和 `dist\StopQQChatExporter.exe`。

手动组装但不自动启动：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Prepare-Portable.ps1
```

如 QQ 位于非默认位置，可追加：

```powershell
-QQAppDirectory 'D:\Program Files\Tencent\QQNT\versions\<版本>\resources\app'
```

## 许可证

本仓库原创代码以 **GNU GPL v3 或更高版本**发布，见 `LICENSE.txt`。第三方名称、来源和许可边界见 `THIRD-PARTY-NOTICES.txt`。第三方组件保持原样，其许可证不因本启动器而改变。
