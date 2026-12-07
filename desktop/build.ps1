# Build an isolated, self-contained Windows folder and archive.
$ErrorActionPreference = 'Stop'
$desktop = $PSScriptRoot
$root = Split-Path -Parent $desktop
$python = Join-Path $root 'app/.venv/Scripts/python.exe'
$dotnet = Join-Path $root '.tools/dotnet/dotnet.exe'
if (!(Test-Path -LiteralPath $dotnet -PathType Leaf)) { $dotnet = 'dotnet' }
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw '缺少 app/.venv 的 Python' }
$env:DOTNET_CLI_HOME = Join-Path $root '.tools/dotnet-home'
$env:NUGET_PACKAGES = Join-Path $root '.tools/avalonia-nuget'
$version = Get-Date -Format 'yyyyMMdd-HHmmss'
$release = Join-Path $desktop "dist/$version"
$work = Join-Path $root ".tools/desktop-package/$version"
$pack = Join-Path $release 'StrongholdAssistant'
[void][IO.Directory]::CreateDirectory($release)

& $dotnet publish (Join-Path $desktop 'StrongholdAssistant.Desktop.csproj') -c Release -r win-x64 --self-contained true -o $pack
if ($LASTEXITCODE -ne 0) { throw 'Avalonia 分发构建失败' }

$backend = Join-Path $pack 'backend'
$argsForWorker = @('-B', '-m', 'PyInstaller', '--noconfirm', '--distpath', $pack,
    '--workpath', (Join-Path $work 'build'), (Join-Path $desktop 'worker.spec'))
& $python @argsForWorker
if ($LASTEXITCODE -ne 0) { throw 'Python 运行时打包失败' }

$exe = Join-Path $pack 'StrongholdAssistant.exe'
Move-Item -LiteralPath (Join-Path $pack 'StrongholdAssistant.Desktop.exe') -Destination $exe
foreach ($file in @($exe, (Join-Path $pack 'coreclr.dll'),
        (Join-Path $backend 'StrongholdWorker.exe'), (Join-Path $backend '_internal/maa/bin/MaaFramework.dll'))) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "分发文件缺失：$file" }
}
if (!(Get-ChildItem -LiteralPath (Join-Path $backend '_internal') -Filter 'python*.dll' -File)) {
    throw '分发目录缺少 Python DLL'
}
$archive = Join-Path $release 'StrongholdAssistant-Windows.zip'
Compress-Archive -LiteralPath $pack -DestinationPath $archive
Write-Output $archive
