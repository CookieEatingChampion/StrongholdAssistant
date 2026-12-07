@echo off
setlocal
set "root=%~dp0.."
set "dotnet=dotnet"
if exist "%root%\.tools\dotnet\dotnet.exe" set "dotnet=%root%\.tools\dotnet\dotnet.exe"
set "DOTNET_CLI_HOME=%root%\.tools\dotnet-home"
set "NUGET_PACKAGES=%root%\.tools\avalonia-nuget"
"%dotnet%" run --project "%~dp0StrongholdAssistant.Desktop.csproj" %*
if errorlevel 1 pause
