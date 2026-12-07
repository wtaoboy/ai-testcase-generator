$ErrorActionPreference = "Stop"

# Ensure uv is available in PATH
if (Test-Path "$env:USERPROFILE\.local\bin") {
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "未检测到 uv，请先安装: powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`"" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "已从 .env.example 生成本地 .env 配置文件" -ForegroundColor Yellow
}

Write-Host "同步依赖环境..." -ForegroundColor Cyan
uv sync --locked

Write-Host "启动 AI Testcase Generator 本地服务..." -ForegroundColor Green
uv run ai-testcase-generator serve
