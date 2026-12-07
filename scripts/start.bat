@echo off
setlocal

cd /d "%~dp0\.."

if exist "%USERPROFILE%\.local\bin" (
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

where uv >nul 2>nul
if errorlevel 1 (
    echo [ERROR] uv is not installed. Please install uv in PowerShell:
    echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    pause
    exit /b 1
)

if not exist ".env" (
    if exist ".env.example" (
        copy /y ".env.example" ".env" >nul
        echo Created .env from .env.example
    )
)

echo Syncing dependencies with uv...
uv sync --locked
if errorlevel 1 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)

echo Starting AI Testcase Generator at http://127.0.0.1:8000 ...
uv run ai-testcase-generator serve
