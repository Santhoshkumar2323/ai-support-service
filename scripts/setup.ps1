$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..")

$python = ".\.venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Virtual environment is missing"
}

docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0) {
    throw "Docker engine is unavailable"
}

& $python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Pip upgrade failed"
}

& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed"
}

& $python -m pip check
if ($LASTEXITCODE -ne 0) {
    throw "Dependency conflict detected"
}

docker compose up -d --wait
if ($LASTEXITCODE -ne 0) {
    throw "PostgreSQL startup failed"
}

@'
import os
import psycopg
from dotenv import load_dotenv

load_dotenv(".env")

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")

print("pgvector initialized")
'@ | & $python -

if ($LASTEXITCODE -ne 0) {
    throw "pgvector initialization failed"
}

docker compose ps