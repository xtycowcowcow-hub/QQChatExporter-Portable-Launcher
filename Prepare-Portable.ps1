[CmdletBinding()]
param(
    [string]$OutputDirectory = "",
    [string]$CacheDirectory = "",
    [string]$QQAppDirectory = "",
    [switch]$StartAfterBuild
)

$ErrorActionPreference = "Stop"
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $PSScriptRoot "QQChatExporter" }
if (-not $CacheDirectory) { $CacheDirectory = Join-Path $PSScriptRoot "cache" }
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$QceUrl = "https://github.com/shuakami/qq-chat-exporter/releases/download/v6.4.4/NapCat-QCE-Windows-x64-v6.4.4.zip"
$QceSha256 = "f02b8f1040830c6002916156f85ace16d804fe0bdce1f9e9989191930698c049"
$NapCatUrl = "https://github.com/XingYunStar/NapCatQQ/releases/download/v4.18.42/NapCat.Shell.Windows.Node.zip"
$NapCatSha256 = "77397ac38d66f46383e48f08f35d5f9d37ec575c22069f62d6c600e73b4521ed"
$PythonUrl = "https://registry.npmmirror.com/-/binary/python/3.12.10/python-3.12.10-embed-amd64.zip"
$PythonSha256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
$PillowUrl = "https://pypi.tuna.tsinghua.edu.cn/packages/8c/ce/e7dfc873bdd9828f3b6e5c2bbb74e47a98ec23cc5c74fc4e54462f0d9204/pillow-11.3.0-cp312-cp312-win_amd64.whl"
$PillowSha256 = "a6444696fce635783440b7f7a9fc24b3ad10a9ea3f0ab66c5905be1c19ccf17d"

function Write-JsonFile {
    param([string]$Path, $Value)
    $parent = Split-Path -Parent $Path
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
    $json = $Value | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($Path, $json + "`n", (New-Object Text.UTF8Encoding($false)))
}

function Get-Sha256 {
    param([string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Ensure-Download {
    param([string]$Url, [string]$Sha256, [string]$Destination)
    if (Test-Path -LiteralPath $Destination) {
        if ((Get-Sha256 $Destination) -eq $Sha256) {
            Write-Host "[OK] 使用已校验的缓存：$(Split-Path -Leaf $Destination)"
            return
        }
        throw "缓存文件校验失败：$Destination`n请手动移走该缓存后重试，程序不会覆盖它。"
    }
    $temporary = $Destination + ".download"
    Write-Host "[下载] $Url"
    Invoke-WebRequest -Uri $Url -OutFile $temporary -UseBasicParsing
    if ((Get-Sha256 $temporary) -ne $Sha256) {
        throw "下载文件的 SHA-256 不匹配，已阻止使用：$temporary"
    }
    Move-Item -LiteralPath $temporary -Destination $Destination
    Write-Host "[OK] SHA-256 校验通过"
}

function Resolve-PackageRoot {
    param([string]$Path, [string]$Marker)
    if (Test-Path -LiteralPath (Join-Path $Path $Marker)) { return $Path }
    foreach ($directory in (Get-ChildItem -LiteralPath $Path -Directory)) {
        if (Test-Path -LiteralPath (Join-Path $directory.FullName $Marker)) { return $directory.FullName }
    }
    throw "压缩包结构不符合预期，缺少 $Marker"
}

function Find-QQAppDirectory {
    param([string]$ExplicitPath)
    if ($ExplicitPath) {
        $candidate = [IO.Path]::GetFullPath($ExplicitPath)
        if ((Test-Path -LiteralPath (Join-Path $candidate "wrapper.node")) -and
            (Test-Path -LiteralPath (Join-Path $candidate "major.node")) -and
            (Test-Path -LiteralPath (Join-Path $candidate "package.json"))) {
            return $candidate
        }
        throw "指定的 QQ 目录缺少 wrapper.node、major.node 或 package.json：$candidate"
    }

    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramW6432, "C:\Program Files", "D:\Program Files")) {
        if ($base) { $roots.Add((Join-Path $base "Tencent\QQNT")) }
    }
    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($root in $roots) {
        $versions = Join-Path $root "versions"
        if (-not (Test-Path -LiteralPath $versions)) { continue }
        foreach ($version in (Get-ChildItem -LiteralPath $versions -Directory)) {
            $app = Join-Path $version.FullName "resources\app"
            if ((Test-Path -LiteralPath (Join-Path $app "wrapper.node")) -and
                (Test-Path -LiteralPath (Join-Path $app "major.node")) -and
                (Test-Path -LiteralPath (Join-Path $app "package.json"))) {
                $candidates.Add($app)
            }
        }
    }
    if ($candidates.Count -eq 0) {
        throw "没有找到本机 QQNT 运行库。请先安装并运行一次新版桌面 QQ，或使用 -QQAppDirectory 指定 resources\app 目录。"
    }
    return ($candidates | Sort-Object { $_ } -Descending | Select-Object -First 1)
}

if (Test-Path -LiteralPath $OutputDirectory) {
    throw "目标目录已存在，未覆盖任何文件：$OutputDirectory`n请换一个输出目录，或手动备份后移走旧目录。"
}
foreach ($launcher in @("QQChatExporter.exe", "StopQQChatExporter.exe")) {
    $path = Join-Path $PSScriptRoot "dist\$launcher"
    if (-not (Test-Path -LiteralPath $path)) {
        throw "缺少 $path。请使用完整发布包，或先运行 build.cmd 构建启动器。"
    }
}

New-Item -ItemType Directory -Force -Path $CacheDirectory | Out-Null
$qceZip = Join-Path $CacheDirectory "NapCat-QCE-Windows-x64-v6.4.4.zip"
$napcatZip = Join-Path $CacheDirectory "NapCat.Shell.Windows.Node-v4.18.42.zip"
$pythonZip = Join-Path $CacheDirectory "python-3.12.10-embed-amd64.zip"
$pillowWheel = Join-Path $CacheDirectory "pillow-11.3.0-cp312-cp312-win_amd64.whl"
Ensure-Download -Url $QceUrl -Sha256 $QceSha256 -Destination $qceZip
Ensure-Download -Url $NapCatUrl -Sha256 $NapCatSha256 -Destination $napcatZip
Ensure-Download -Url $PythonUrl -Sha256 $PythonSha256 -Destination $pythonZip
Ensure-Download -Url $PillowUrl -Sha256 $PillowSha256 -Destination $pillowWheel

$qqApp = Find-QQAppDirectory -ExplicitPath $QQAppDirectory
$qqPackage = Get-Content -LiteralPath (Join-Path $qqApp "package.json") -Raw -Encoding UTF8 | ConvertFrom-Json
$qqVersion = [string]$qqPackage.version
$buildId = [string]$qqPackage.buildVersion
if (-not $buildId) { $buildId = $qqVersion.Split("-")[-1] }
if (-not $qqVersion -or -not $buildId) { throw "QQ package.json 缺少版本信息。" }
Write-Host "[QQ] 使用 $qqVersion：$qqApp"

$buildRoot = Join-Path $PSScriptRoot (".build-" + [Guid]::NewGuid().ToString("N"))
$stage = Join-Path $buildRoot "stage"
$qceExtract = Join-Path $buildRoot "qce"
New-Item -ItemType Directory -Force -Path $stage, $qceExtract | Out-Null

try {
    Write-Host "[组装] 解压 NapCat Node 布局"
    Expand-Archive -LiteralPath $napcatZip -DestinationPath $stage
    $napcatRoot = Resolve-PackageRoot -Path $stage -Marker "node.exe"
    if ($napcatRoot -ne $stage) {
        foreach ($entry in (Get-ChildItem -LiteralPath $napcatRoot -Force)) {
            Move-Item -LiteralPath $entry.FullName -Destination $stage
        }
    }

    Write-Host "[组装] 匹配本机 QQ 运行库"
    $launcherFiles = @("node.exe", "index.js", "config.json", "package.json", "napcat.bat")
    foreach ($entry in (Get-ChildItem -LiteralPath $stage -File)) {
        if ($launcherFiles -contains $entry.Name) { continue }
        $source = Join-Path $qqApp $entry.Name
        if (Test-Path -LiteralPath $source) { Copy-Item -LiteralPath $source -Destination $entry.FullName -Force }
    }
    $sourceWin64 = Join-Path $qqApp "win64"
    if (Test-Path -LiteralPath $sourceWin64) {
        New-Item -ItemType Directory -Force -Path (Join-Path $stage "win64") | Out-Null
        foreach ($source in (Get-ChildItem -LiteralPath $sourceWin64 -File)) {
            Copy-Item -LiteralPath $source.FullName -Destination (Join-Path $stage "win64") -Force
        }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $stage "versions\$qqVersion") | Out-Null
    Copy-Item -LiteralPath (Join-Path $qqApp "major.node") -Destination (Join-Path $stage "versions\$qqVersion\major.node") -Force
    Copy-Item -LiteralPath (Join-Path $qqApp "package.json") -Destination (Join-Path $stage "package.json") -Force
    Write-JsonFile -Path (Join-Path $stage "config.json") -Value @{
        baseVersion = $qqVersion
        curVersion = $qqVersion
        prevVersion = ""
        onErrorVersions = @()
        buildId = $buildId
        unzipRetryCount = 0
    }

    Write-Host "[组装] 集成 QCE 官方插件、服务端和前端"
    Expand-Archive -LiteralPath $qceZip -DestinationPath $qceExtract
    $qceRoot = Resolve-PackageRoot -Path $qceExtract -Marker "qce-server.exe"
    $pluginSource = Join-Path $qceRoot "plugins\napcat-plugin-qce"
    if (-not (Test-Path -LiteralPath $pluginSource)) { throw "QCE 包中缺少 plugins\napcat-plugin-qce。" }
    New-Item -ItemType Directory -Force -Path (Join-Path $stage "napcat\plugins") | Out-Null
    Copy-Item -LiteralPath $pluginSource -Destination (Join-Path $stage "napcat\plugins\napcat-plugin-qce") -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $qceRoot "qce-server.exe") -Destination (Join-Path $stage "napcat\qce-server.exe") -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $stage "napcat\static") | Out-Null
    Copy-Item -LiteralPath (Join-Path $qceRoot "static\qce") -Destination (Join-Path $stage "napcat\static\qce") -Recurse -Force

    Write-JsonFile -Path (Join-Path $stage "napcat\config\napcat.json") -Value @{
        fileLog = $true
        consoleLog = $true
        fileLogLevel = "debug"
        consoleLogLevel = "info"
        packetBackend = "disable"
        packetServer = ""
        o3HookMode = 0
        autoTimeSync = $false
    }
    Write-JsonFile -Path (Join-Path $stage "napcat\config\plugins.json") -Value @{
        "napcat-plugin-builtin" = $true
        "napcat-plugin-qce" = $true
    }
    Write-JsonFile -Path (Join-Path $stage "napcat\config\onebot11.json") -Value @{
        network = @{
            httpServers = @()
            httpSseServers = @()
            httpClients = @()
            websocketServers = @()
            websocketClients = @()
        }
        musicSignUrl = ""
        enableLocalFile2Url = $true
        parseMultMsg = $false
        debug = $false
        heartInterval = 30000
        messagePostFormat = "array"
        reportSelfMessage = $false
        token = ""
    }
    Write-JsonFile -Path (Join-Path $stage "napcat\config\plugins\napcat-plugin-builtin\config.json") -Value @{
        prefix = "#napcat"
        enableReply = $false
        description = "内置插件配置"
    }

    Write-Host "[组装] 配置聊天记录还原工具与独立 Python 运行库"
    $restoreStage = Join-Path $stage "restore"
    $restoreRuntime = Join-Path $restoreStage "runtime"
    New-Item -ItemType Directory -Force -Path $restoreRuntime | Out-Null
    Expand-Archive -LiteralPath $pythonZip -DestinationPath $restoreRuntime
    $pthFile = Get-ChildItem -LiteralPath $restoreRuntime -Filter "python*._pth" | Select-Object -First 1
    if (-not $pthFile) { throw "Python 运行库缺少 python*._pth 配置。" }
    $pthLines = @(Get-Content -LiteralPath $pthFile.FullName | Where-Object {
        $_ -notmatch "^#?\s*import site" -and $_ -ne "site-packages"
    })
    $pthLines += "site-packages"
    $pthLines += "import site"
    [IO.File]::WriteAllLines($pthFile.FullName, [string[]]$pthLines, (New-Object Text.UTF8Encoding($false)))
    $pillowZip = Join-Path $buildRoot "pillow.zip"
    Copy-Item -LiteralPath $pillowWheel -Destination $pillowZip -Force
    Expand-Archive -LiteralPath $pillowZip -DestinationPath (Join-Path $restoreRuntime "site-packages")
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "restore\qqchat_restore.py") -Destination $restoreStage -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "restore\使用说明.txt") -Destination $restoreStage -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "restore\emoji_cache") -Destination (Join-Path $restoreStage "emoji_cache") -Recurse -Force

    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "dist\QQChatExporter.exe") -Destination $stage -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "dist\StopQQChatExporter.exe") -Destination $stage -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "使用说明.txt") -Destination $stage -Force
    $launcherLines = @(
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        "cd /d `"%~dp0`" || exit /b 1",
        "if not exist `"data\qq`" mkdir `"data\qq`"",
        "set `"NAPCAT_QQ_DATA_DIR=%cd%\data\qq`"",
        "set `"NAPCAT_WORKDIR=%cd%\napcat`"",
        "set `"NAPCAT_DISABLE_TIME_SYNC=1`"",
        "set `"NAPCAT_DISABLE_BYPASS=1`"",
        "`"%~dp0node.exe`" `"%~dp0index.js`" %*"
    )
    [IO.File]::WriteAllText((Join-Path $stage "start-qce.bat"), ($launcherLines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding($false)))

    $outputParent = Split-Path -Parent $OutputDirectory
    New-Item -ItemType Directory -Force -Path $outputParent | Out-Null
    Move-Item -LiteralPath $stage -Destination $OutputDirectory
    Write-Host ""
    Write-Host "[完成] 便携版已生成：$OutputDirectory" -ForegroundColor Green
    Write-Host "以后直接运行其中的 QQChatExporter.exe。退出请使用控制窗口的红色按钮。"
    if ($StartAfterBuild) {
        Start-Process -FilePath (Join-Path $OutputDirectory "QQChatExporter.exe") -WorkingDirectory $OutputDirectory
    }
}
finally {
    if (Test-Path -LiteralPath $buildRoot) {
        Remove-Item -LiteralPath $buildRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
