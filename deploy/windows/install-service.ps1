# Установка ECOM Control Tower как Windows-службы через NSSM (вариант без Docker).
# Этап 0 — каркас; полная версия с бэкапами и проверками — этап 7.
#
# Требования: PostgreSQL 16, Python 3.12 + uv, Node 20 (только для сборки фронтенда), NSSM в PATH.
# Запуск (PowerShell от администратора):
#   .\deploy\windows\install-service.ps1 -ServiceUser "DOMAIN\svc_ecom"

param(
    [Parameter(Mandatory = $true)][string]$ServiceUser,
    [string]$ServiceName = "EcomControlTower",
    [int]$Port = 8080
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$EnvFile = Join-Path $Root "deploy\.env"
if (-not (Test-Path $EnvFile)) { throw "Нет файла $EnvFile — скопируйте deploy\.env.example и заполните" }

Write-Host "1/4 Сборка фронтенда"
Push-Location (Join-Path $Root "frontend"); npm ci --no-audit --no-fund; npm run build; Pop-Location

Write-Host "2/4 Зависимости бэкенда"
Push-Location (Join-Path $Root "backend"); uv sync --frozen --no-dev

Write-Host "3/4 Миграции"
uv run alembic upgrade head
Pop-Location

Write-Host "4/4 Регистрация службы $ServiceName"
$Backend = Join-Path $Root "backend"
$Uv = (Get-Command uv).Source
nssm install $ServiceName $Uv "run uvicorn app.main:app --host 0.0.0.0 --port $Port"
nssm set $ServiceName AppDirectory $Backend
nssm set $ServiceName ObjectName $ServiceUser
nssm set $ServiceName AppStdout (Join-Path $Root "logs\service.out.log")
nssm set $ServiceName AppStderr (Join-Path $Root "logs\service.err.log")
nssm set $ServiceName AppRotateFiles 1
New-Item -ItemType Directory -Force -Path (Join-Path $Root "logs") | Out-Null
Write-Host "Готово. Пароль служебной учётной записи задайте: nssm set $ServiceName ObjectName $ServiceUser <пароль>"
Write-Host "Далее: uv run python -m app.cli check-connections"
