#!/usr/bin/env python3
from pathlib import Path
import subprocess
import sys
import zipfile

root = Path(__file__).resolve().parent
output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root / 'QQChatExporter-Portable-Launcher-v1.1.0.zip'
files = [
    '.gitattributes', '.gitignore', 'LICENSE.txt', 'Prepare-Portable.ps1', 'README.md',
    'RELEASE_NOTES.md', 'THIRD-PARTY-NOTICES.txt', 'build.cmd',
    'dist/QQChatExporter.exe', 'dist/StopQQChatExporter.exe',
    'package_release.py', 'src/Launcher.cs', 'src/RestoreForm.cs', 'verify_release.py',
    'restore/qqchat_restore.py', 'restore/使用说明.txt', '使用说明.txt', '首次使用-生成便携版.cmd',
]
files += sorted(path.relative_to(root).as_posix() for path in (root / 'restore' / 'emoji_cache').glob('*.gif'))
output.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for name in files:
        data = (root / name).read_bytes()
        info = zipfile.ZipInfo(name, date_time=(2026, 12, 29, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        archive.writestr(info, data)
subprocess.run([sys.executable, str(root / 'verify_release.py'), str(output)], check=True)
