# 一键打包：清理旧产物 -> PyInstaller -> 提示输出位置
# 用法：右键“使用 PowerShell 运行”，或在终端执行 .\build-legacy-desktop.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 优先用本目录的 .venv，没有才回退到系统 python
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

& $py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "当前解释器没装 PyInstaller：$py" -ForegroundColor Yellow
    Write-Host "先执行：.\.venv\Scripts\python -m pip install pyinstaller" -ForegroundColor Yellow
    exit 1
}

$root = [System.IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
$appName = 'StrongholdAssistant'
$buildDir = [System.IO.Path]::GetFullPath((Join-Path $root 'build'))
$distDir = [System.IO.Path]::GetFullPath((Join-Path $root 'dist'))
if ((Split-Path $buildDir -Parent) -ne $root -or (Split-Path $distDir -Parent) -ne $root) {
    throw '构建目录不在 项目根目录内，停止清理。'
}
# 旧分发版可能有玩家评分；先合并回开发库，再清理旧包。
$existingPackages = @($appName, '卫戍模拟器') | Where-Object {
    $folder = Join-Path $distDir $_
    (Test-Path -LiteralPath (Join-Path $folder "$_.exe")) -and
    (Test-Path -LiteralPath (Join-Path $folder 'recommendations.sqlite'))
}
if ($existingPackages) {
    & $py (Join-Path $root 'tools\video_research.py') publish
    if ($LASTEXITCODE -ne 0) { throw '旧分发版评分合并失败，停止清理。' }
}
if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
if (Test-Path -LiteralPath $distDir)  { Remove-Item -LiteralPath $distDir -Recurse -Force }

& $py -m PyInstaller --noconfirm --clean legacy-desktop.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）" }

$exe = Join-Path $distDir "$appName\$appName.exe"
if (Test-Path $exe) {
    $recoDb = Join-Path $PSScriptRoot "assets\data\recommendations.sqlite"
    if (Test-Path -LiteralPath $recoDb) {
        & $py (Join-Path $PSScriptRoot "tools\video_research.py") publish
        if ($LASTEXITCODE -ne 0) { throw "阵容库同步到 dist 失败" }
    }
    $internal = Join-Path (Split-Path $exe) '_internal'
    $runtime = Get-ChildItem -LiteralPath $internal -Filter 'python*.dll' -File -ErrorAction SilentlyContinue
    if (-not $runtime) { throw '分发目录缺少 Python 运行库，停止交付。' }
    Copy-Item -LiteralPath (Join-Path $root 'docs\跨电脑使用说明.txt') -Destination (Split-Path $exe) -Force
    $archive = [System.IO.Path]::GetFullPath((Join-Path $distDir "$appName-Windows.zip"))
    if ((Split-Path $archive -Parent) -ne $distDir) { throw '压缩包路径越界。' }
    Compress-Archive -LiteralPath (Split-Path $exe) -DestinationPath $archive -Force
    $size = (Get-ChildItem (Split-Path $exe) -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
    # build/ 只是 PyInstaller 中间产物，成功后只保留 dist/ 分发目录。
    if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
    Write-Host ("完成：{0}（整个文件夹 {1:N1} MB，一起分发）" -f $exe, $size) -ForegroundColor Green
    Write-Host ("跨电脑分发：{0}（解压后再运行 exe）" -f $archive) -ForegroundColor Green
} else {
    Write-Host "打包失败，看上面的日志" -ForegroundColor Red
    exit 1
}
