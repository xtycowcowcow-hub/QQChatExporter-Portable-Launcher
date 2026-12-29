#!/usr/bin/env python3
from pathlib import Path, PurePosixPath
import hashlib
import json
import sys
import zipfile

REQUIRED = {
    '.gitattributes',
    '.gitignore',
    'LICENSE.txt',
    'Prepare-Portable.ps1',
    'README.md',
    'RELEASE_NOTES.md',
    'THIRD-PARTY-NOTICES.txt',
    'build.cmd',
    'package_release.py',
    'dist/QQChatExporter.exe',
    'dist/StopQQChatExporter.exe',
    'src/Launcher.cs',
    'src/RestoreForm.cs',
    'restore/qqchat_restore.py',
    'restore/使用说明.txt',
    'restore/emoji_cache/e3.gif',
    'restore/emoji_cache/e14.gif',
    'restore/emoji_cache/e41.gif',
    'restore/emoji_cache/e314.gif',
    'restore/emoji_cache/e539.gif',
    'restore/emoji_cache/e541.gif',
    'restore/emoji_cache/market_c28a9371c761dacb56a6b5b2.gif',
    'verify_release.py',
    '使用说明.txt',
    '首次使用-生成便携版.cmd',
}
ALLOWED_EXECUTABLES = {'dist/QQChatExporter.exe', 'dist/StopQQChatExporter.exe'}
FORBIDDEN_DIRECTORIES = {
    '.git', 'cache', 'data', 'downloads', 'exports', 'logs', 'QQChatExporter',
    'scheduled-exports', 'userdata', 'verification', 'runtime', '__pycache__',
}
FORBIDDEN_NAMES = {
    'security.json', 'webui.json', 'qrcode.png', 'qrcode.jpg', 'qrcode.jpeg',
    'napcat-qce-windows-x64-v6.4.4.zip', 'napcat.shell.windows.node-v4.18.42.zip',
    'python-3.12.10-embed-amd64.zip', 'pillow-11.3.0-cp312-cp312-win_amd64.whl',
}
FORBIDDEN_SUFFIXES = {'.db', '.db-wal', '.db-shm', '.sqlite', '.sqlite3', '.log', '.zip', '.whl'}


def fail(message):
    raise SystemExit('发布包校验失败：' + message)


def main():
    if len(sys.argv) != 2:
        raise SystemExit('用法：python verify_release.py <发布 ZIP 路径>')
    archive_path = Path(sys.argv[1]).resolve()
    if not archive_path.is_file():
        fail('文件不存在')
    names = []
    with zipfile.ZipFile(archive_path) as archive:
        damaged = archive.testzip()
        if damaged:
            fail('CRC 错误：' + damaged)
        for info in archive.infolist():
            name = info.filename
            if '\\' in name or '\x00' in name:
                fail('非法路径：' + repr(name))
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or (path.parts and ':' in path.parts[0]):
                fail('路径穿越或绝对路径：' + name)
            lowered_parts = {part.lower() for part in path.parts}
            if lowered_parts & {part.lower() for part in FORBIDDEN_DIRECTORIES}:
                fail('包含运行数据或缓存目录：' + name)
            if path.name.lower() in FORBIDDEN_NAMES:
                fail('包含敏感文件或第三方组件：' + name)
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                fail('包含数据库、日志或嵌套压缩包：' + name)
            if path.suffix.lower() == '.exe' and name not in ALLOWED_EXECUTABLES:
                fail('包含未许可的可执行文件：' + name)
            if info.file_size > 5 * 1024 * 1024:
                fail('包含异常大文件：' + name)
            names.append(name)
        if len(names) != len(set(names)):
            fail('存在重复文件')
        missing = REQUIRED - set(names)
        if missing:
            fail('缺少必需文件：' + ', '.join(sorted(missing)))
        if not archive.read('Prepare-Portable.ps1').startswith(b'\xef\xbb\xbf'):
            fail('PowerShell 脚本缺少 UTF-8 BOM')
        for name in ('build.cmd', '首次使用-生成便携版.cmd'):
            content = archive.read(name)
            if b'\r\n' not in content or content.replace(b'\r\n', b'').find(b'\n') >= 0:
                fail(name + ' 不是完整 CRLF 格式')
        prepare = archive.read('Prepare-Portable.ps1').decode('utf-8-sig')
        for pinned_hash in (
            'f02b8f1040830c6002916156f85ace16d804fe0bdce1f9e9989191930698c049',
            '77397ac38d66f46383e48f08f35d5f9d37ec575c22069f62d6c600e73b4521ed',
            '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3',
            'a6444696fce635783440b7f7a9fc24b3ad10a9ea3f0ab66c5905be1c19ccf17d',
        ):
            if pinned_hash not in prepare:
                fail('固定组件 SHA-256 缺失')
    result = {
        'archive': str(archive_path),
        'files': len(names),
        'bytes': archive_path.stat().st_size,
        'sha256': hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        'crc': 'OK',
        'pathSafety': 'OK',
        'requiredFiles': 'OK',
        'sensitiveDataExclusions': 'OK',
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
