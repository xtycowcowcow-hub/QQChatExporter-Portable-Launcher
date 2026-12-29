@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
if not exist "dist\QQChatExporter.exe" (
    call build.cmd
    if errorlevel 1 goto :failed
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Prepare-Portable.ps1" -StartAfterBuild
if errorlevel 1 goto :failed
exit /b 0
:failed
echo.
echo 生成失败。请保留本窗口中的错误信息，核对网络、QQ 安装情况和目标目录后重试。
pause
exit /b 1
