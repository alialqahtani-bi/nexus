<#
Set up the NEXUS database on a NEW machine (PostgreSQL 16+ already installed).

    .\scripts\setup_database.ps1

Creates roles nexus_app (owner) and nexus_reader (read-only, 15 s timeout), database "nexus",
schemas staging / mart / app, and writes .env with generated passwords.
It STOPS without changing anything if the database or roles already exist, or if .env exists.
Asks for the postgres password once.
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
$EnvFile = Join-Path $Root ".env"
$Psql = (Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\psql.exe" -ErrorAction SilentlyContinue |
         Sort-Object FullName -Descending | Select-Object -First 1).FullName
if (-not $Psql) { throw "PostgreSQL not found in C:\Program Files\PostgreSQL" }
if (Test-Path $EnvFile) { throw ".env already exists in $Root. Nothing was changed." }

function New-Secret {
    $b = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    ($b | ForEach-Object { $_.ToString("x2") }) -join ""
}
$appPw = New-Secret
$readPw = New-Secret
$sql = @"
DO `$`$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_database WHERE datname = 'nexus')
     OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('nexus_app', 'nexus_reader')) THEN
    RAISE EXCEPTION 'database nexus or its roles already exist - nothing changed';
  END IF;
END `$`$;
CREATE ROLE nexus_app LOGIN PASSWORD '$appPw';
CREATE ROLE nexus_reader LOGIN PASSWORD '$readPw';
ALTER ROLE nexus_reader SET default_transaction_read_only = on;
ALTER ROLE nexus_reader SET statement_timeout = '15s';
CREATE DATABASE nexus OWNER nexus_app;
REVOKE CONNECT ON DATABASE nexus FROM PUBLIC;
GRANT CONNECT ON DATABASE nexus TO nexus_app, nexus_reader;
\connect nexus
CREATE SCHEMA staging AUTHORIZATION nexus_app;
CREATE SCHEMA mart AUTHORIZATION nexus_app;
CREATE SCHEMA app AUTHORIZATION nexus_app;
GRANT USAGE ON SCHEMA mart TO nexus_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE nexus_app IN SCHEMA mart GRANT SELECT ON TABLES TO nexus_reader;
"@
$tmp = Join-Path $env:TEMP "nexus_setup_db.sql"
try {
    [IO.File]::WriteAllText($tmp, $sql)
    & $Psql -U postgres -h localhost -d postgres -v ON_ERROR_STOP=1 -q -f $tmp
    if ($LASTEXITCODE -ne 0) { throw "database setup failed; see the message above" }
} finally {
    Remove-Item $tmp -ErrorAction SilentlyContinue
}
$lines = Get-Content (Join-Path $Root ".env.example") | ForEach-Object {
    $_ -replace '^NEXUS_APP_PASSWORD=.*', "NEXUS_APP_PASSWORD=$appPw" `
       -replace '^NEXUS_READER_PASSWORD=.*', "NEXUS_READER_PASSWORD=$readPw"
}
[IO.File]::WriteAllLines($EnvFile, $lines)
Write-Host "Database 'nexus' ready and .env written." -ForegroundColor Green
Write-Host "Next: add GEMINI_API_KEY to .env (optional), then run:"
Write-Host "  .\.venv\Scripts\python.exe scripts\generate_company_data.py"
Write-Host "  .\.venv\Scripts\python.exe scripts\load_company_data.py"
Write-Host "  .\nexus.ps1 doctor"
