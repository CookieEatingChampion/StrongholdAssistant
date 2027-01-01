# Build an isolated, self-contained Windows folder and archive.
param(
    [ValidatePattern('^v?[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$')]
    [string]$Version
)
$ErrorActionPreference = 'Stop'
$desktop = $PSScriptRoot
$root = Split-Path -Parent $desktop
$python = Join-Path $root '.venv/Scripts/python.exe'
$dotnet = Join-Path $root '.tools/dotnet/dotnet.exe'
if (!(Test-Path -LiteralPath $dotnet -PathType Leaf)) { $dotnet = 'dotnet' }
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw '缺少 .venv 的 Python' }
$env:DOTNET_CLI_HOME = Join-Path $root '.tools/dotnet-home'
$env:NUGET_PACKAGES = Join-Path $root '.tools/avalonia-nuget'
$versionLabel = if ($Version) { $Version } else { Get-Date -Format 'yyyyMMdd-HHmmss' }
$release = Join-Path $desktop "dist/$versionLabel"
$work = Join-Path $root ".tools/desktop-package/$versionLabel"
$pack = Join-Path $release 'StrongholdAssistant'
[void][IO.Directory]::CreateDirectory($release)

$publishArgs = @('publish', (Join-Path $desktop 'StrongholdAssistant.Desktop.csproj'),
    '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true', '-o', $pack)
if ($Version) { $publishArgs += '-p:Version=' + ($Version -replace '^v', '') }
& $dotnet @publishArgs
if ($LASTEXITCODE -ne 0) { throw 'Avalonia 分发构建失败' }

$backend = Join-Path $pack 'backend'
$argsForWorker = @('-B', '-m', 'PyInstaller', '--noconfirm', '--distpath', $pack,
    '--workpath', (Join-Path $work 'build'), (Join-Path $desktop 'worker.spec'))
& $python @argsForWorker
if ($LASTEXITCODE -ne 0) { throw 'Python 运行时打包失败' }

# 用分发目录中的后端离线加载赛季索引，避免打包时遗漏二进制资源。
& (Join-Path $backend 'StrongholdWorker.exe') --check-scene-index
if ($LASTEXITCODE -ne 0) { throw '场面识别索引校验失败' }

& $python (Join-Path $root 'tools/package_alpha.py') (Join-Path $pack 'alphaark')
if ($LASTEXITCODE -ne 0) { throw 'AlphaArk 引擎构建失败' }
& $python (Join-Path $root 'tools/check_alpha_package.py') $pack
if ($LASTEXITCODE -ne 0) { throw '发行版内置模型推理失败' }

$serviceTools = Join-Path $pack 'tools'
[void][IO.Directory]::CreateDirectory($serviceTools)
foreach ($script in @('AlphaArk.cmd', 'alpha_snapshot.rs', 'setup_alpha_ark.py', 'start_alpha_ark.py', 'run_liuxing.cjs')) {
    Copy-Item -LiteralPath (Join-Path $root "tools/$script") -Destination $serviceTools
}
Copy-Item -LiteralPath (Join-Path $root 'docs/live-advisor.md') -Destination $serviceTools
Copy-Item -LiteralPath (Join-Path $root 'docs/tactics.md') -Destination $serviceTools
$driver = Join-Path $serviceTools 'liuxing-driver'
[void][IO.Directory]::CreateDirectory($driver)
foreach ($file in @('package.json', 'package-lock.json')) {
    Copy-Item -LiteralPath (Join-Path $root "tools/liuxing-driver/$file") -Destination $driver
}
& npm.cmd ci --prefix $driver --ignore-scripts --no-audit --no-fund --no-bin-links
if ($LASTEXITCODE -ne 0) { throw '流形本地浏览器驱动安装失败' }
$exe = Join-Path $pack 'StrongholdAssistant.exe'
Move-Item -LiteralPath (Join-Path $pack 'StrongholdAssistant.Desktop.exe') -Destination $exe -Force
foreach ($file in @($exe, (Join-Path $pack 'coreclr.dll'),
        (Join-Path $backend 'StrongholdWorker.exe'), (Join-Path $backend '_internal/maa/bin/MaaFramework.dll'))) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "分发文件缺失：$file" }
}
if (!(Get-ChildItem -LiteralPath (Join-Path $backend '_internal') -Filter 'python*.dll' -File)) {
    throw '分发目录缺少 Python DLL'
}
$archiveName = if ($Version) { "StrongholdAssistant-Windows-$Version.zip" } else { 'StrongholdAssistant-Windows.zip' }
$archive = Join-Path $release $archiveName
Compress-Archive -LiteralPath $pack -DestinationPath $archive -Force
Write-Output $archive
