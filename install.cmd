@echo off
setlocal
rem MCP Socket for Substance 3D Painter - auto installer (mcp-socket family).
rem Double-click this file inside the unpacked release, or drag the release
rem zip or folder onto it. It finds Painter, its Python and your agent harnesses.
rem
rem Options are passed through, for example:
rem     install.cmd --dry-run        show the plan, change nothing
rem     install.cmd --no-register    install the plugin only
rem     install.cmd --skip codex     leave one harness config alone

set "HERE=%~dp0"
set "PYRUN="

rem 1) Python shipped with Substance 3D Painter: registry, then default folders.
for %%H in ("HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall" "HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall") do (
    if not defined PYRUN for /f "tokens=2,*" %%A in ('reg query %%H /s /f "Substance 3D Painter" /d 2^>nul ^| findstr /i /c:"InstallLocation"') do (
        if not defined PYRUN if exist "%%~B\resources\pythonsdk\python.exe" set "PYRUN="%%~B\resources\pythonsdk\python.exe""
    )
)
if not defined PYRUN for %%D in ("%ProgramFiles%\Adobe\Adobe Substance 3D Painter" "%ProgramFiles(x86)%\Adobe\Adobe Substance 3D Painter" "%ProgramFiles%\Steam\steamapps\common\Substance 3D Painter" "%ProgramFiles(x86)%\Steam\steamapps\common\Substance 3D Painter") do (
    if not defined PYRUN if exist "%%~D\resources\pythonsdk\python.exe" set "PYRUN="%%~D\resources\pythonsdk\python.exe""
)

rem 2) Any other Python 3 on this machine.
if not defined PYRUN (
    py -3 --version >nul 2>&1 && set "PYRUN=py -3"
)

if not defined PYRUN (
    echo [MCP Socket] No Python found on this machine.
    echo              Install Python 3 from python.org and run this file again,
    echo              or run install_substance_mcp.py with any Python 3.8+.
    pause
    exit /b 1
)

%PYRUN% "%HERE%install_substance_mcp.py" %*
set "RC=%ERRORLEVEL%"
echo.
if not defined MCP_NO_PAUSE pause
exit /b %RC%
