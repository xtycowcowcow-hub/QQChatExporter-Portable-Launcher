@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "dist" mkdir "dist"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
    echo 未找到 .NET Framework 4.x C# 编译器。
    exit /b 1
)
"%CSC%" /nologo /target:winexe /platform:anycpu /out:dist\QQChatExporter.exe /r:System.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.Drawing.dll src\Launcher.cs src\RestoreForm.cs || exit /b 1
"%CSC%" /nologo /target:winexe /platform:anycpu /define:STOP_MODE /out:dist\StopQQChatExporter.exe /r:System.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.Drawing.dll src\Launcher.cs src\RestoreForm.cs || exit /b 1
echo 启动器构建完成：dist\QQChatExporter.exe
