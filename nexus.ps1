<#
NEXUS command runner. Use it from the NEXUS folder in PowerShell:

    .\nexus.ps1 help
    .\nexus.ps1 setup          # create .venv and install requirements (new machine)
    .\nexus.ps1 doctor         # check everything NEXUS needs (read-only)
    .\nexus.ps1 test           # offline unit tests (no database, no Power BI)
    .\nexus.ps1 ask "question" # ask the agents a business question (needs database + Gemini key)
    .\nexus.ps1 detect         # run the analyst detectors and score them (needs database only)
    .\nexus.ps1 report         # build the Arabic executive report in reports\ (needs database only)
    .\nexus.ps1 web            # local web interface at http://127.0.0.1:8765 (Ctrl+C to stop)
    .\nexus.ps1 pbi-login      # copy the read-only DB password for the Power BI login dialog
    .\nexus.ps1 reconcile      # SQL vs DAX on every KPI (Power BI must be open with the model refreshed)
    .\nexus.ps1 live           # live checks: LLM, SQL vs DAX reconciliation (Power BI must be open)
    .\nexus.ps1 backup         # back up project files + database to ..\NEXUS-backups
    .\nexus.ps1 restore-check  # prove the latest backup can be restored (changes nothing)
#>
param([string]$Command = "help", [string]$Question = "")

$Root    = $PSScriptRoot
$Py      = Join-Path $Root ".venv\Scripts\python.exe"
$PgBin   = "C:\Program Files\PostgreSQL\18\bin"
$Backups = Join-Path (Split-Path $Root -Parent) "NEXUS-backups"

function Need-Venv {
    if (-not (Test-Path $Py)) { Write-Host "No .venv found. Run: .\nexus.ps1 setup" -ForegroundColor Red; exit 1 }
}

function Run-Step($title, [scriptblock]$block) {
    Write-Host ""
    Write-Host "== $title" -ForegroundColor Cyan
    & $block
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $title" -ForegroundColor Red; return $false }
    return $true
}

Push-Location $Root
try {
    switch ($Command) {
        "setup" {
            if (-not (Test-Path $Py)) { python -m venv (Join-Path $Root ".venv") }
            & $Py -m pip install --upgrade pip --quiet
            & $Py -m pip install -r (Join-Path $Root "requirements.txt")
            if ($LASTEXITCODE -eq 0) { Write-Host "Setup done. Next: .\nexus.ps1 doctor" -ForegroundColor Green }
        }
        "doctor" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\doctor.py")
        }
        "test" {
            Need-Venv
            & $Py -m pytest -q
        }
        "ask" {
            Need-Venv
            if (-not $Question) { Write-Host 'Usage: .\nexus.ps1 ask "your question"' -ForegroundColor Yellow; exit 2 }
            & $Py (Join-Path $Root "scripts\ask.py") $Question
        }
        "detect" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\detect.py")
        }
        "report" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\report.py")
        }
        "web" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\web.py")
        }
        "pbi-login" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\pbi_login.py")
        }
        "reconcile" {
            Need-Venv
            & $Py (Join-Path $Root "scripts\reconcile_kpis.py")
        }
        "live" {
            Need-Venv
            $results = @()
            $results += Run-Step "LLM connection (Gemini)" { & $Py scripts\llm_smoke_test.py }
            $results += Run-Step "SQL vs DAX reconciliation (needs Power BI Desktop open)" { & $Py scripts\reconcile_kpis.py }
            $passed = ($results | Where-Object { $_ }).Count
            Write-Host ""
            Write-Host "$passed of $($results.Count) live checks passed" -ForegroundColor $(if ($passed -eq $results.Count) { "Green" } else { "Yellow" })
        }
        "backup" {
            $stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
            $bk = Join-Path $Backups $stamp
            New-Item -ItemType Directory -Force -Path $bk | Out-Null
            $name = Split-Path $Root -Leaf
            tar.exe -czf (Join-Path $bk "NEXUS_files.tar.gz") -C (Split-Path $Root -Parent) --exclude "$name/.venv" $name
            # Ask once; the password lives only in this process's environment and is removed right after.
            $sec = Read-Host "postgres password (for the database backup)" -AsSecureString
            $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
                [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
            try {
                & "$PgBin\pg_dump.exe" -U postgres -h localhost -d nexus -F c -f (Join-Path $bk "nexus_db.dump")
                $dumpOk = $LASTEXITCODE -eq 0
                & "$PgBin\pg_dumpall.exe" -U postgres -h localhost --globals-only -f (Join-Path $bk "db_roles.sql")
                $rolesOk = $LASTEXITCODE -eq 0
            } finally {
                Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            }
            Get-ChildItem $bk | Select-Object Name, Length | Format-Table -AutoSize
            $dump = Get-Item (Join-Path $bk "nexus_db.dump") -ErrorAction SilentlyContinue
            if ($dumpOk -and $rolesOk -and $dump -and $dump.Length -gt 0) {
                Write-Host "Backup saved in $bk" -ForegroundColor Green
            } else {
                Write-Host "BACKUP INCOMPLETE: the database part failed (wrong or empty password?)." -ForegroundColor Red
                Write-Host "The incomplete folder was renamed so restore-check never uses it. Run backup again." -ForegroundColor Red
                Rename-Item $bk ($stamp + "_FAILED")
                exit 1
            }
        }
        "restore-check" {
            $bk = (Get-ChildItem $Backups -Directory | Where-Object { $_.Name -notlike "*_FAILED" } |
                   Sort-Object Name | Select-Object -Last 1).FullName
            if (-not $bk) { Write-Host "No backup found in $Backups" -ForegroundColor Red; exit 1 }
            $t = Join-Path $env:TEMP "nexus_restore_check"
            if (Test-Path $t) { Remove-Item -Recurse -Force $t }
            New-Item -ItemType Directory $t | Out-Null
            try {
                tar.exe -xzf (Join-Path $bk "NEXUS_files.tar.gz") -C $t
                $files = (Get-ChildItem $t -Recurse -File -Force | Measure-Object).Count
                & "$PgBin\pg_restore.exe" -f (Join-Path $t "db.sql") (Join-Path $bk "nexus_db.dump")
                $tables = (Select-String -Path (Join-Path $t "db.sql") -Pattern "^COPY mart\." | Measure-Object).Count
                Write-Host "Backup   : $bk"
                Write-Host "Files    : $files restored"
                Write-Host "Tables   : $tables with data"
                if ($files -gt 0 -and $tables -gt 0) { Write-Host "RESTORE CHECK PASSED (nothing was changed)" -ForegroundColor Green }
                else { Write-Host "RESTORE CHECK FAILED" -ForegroundColor Red }
            } finally {
                Remove-Item -Recurse -Force $t -ErrorAction SilentlyContinue
            }
        }
        default {
            Write-Host "NEXUS commands:" -ForegroundColor Cyan
            Write-Host "  .\nexus.ps1 setup          create .venv and install requirements"
            Write-Host "  .\nexus.ps1 doctor         check everything NEXUS needs (read-only)"
            Write-Host "  .\nexus.ps1 test           offline unit tests"
            Write-Host '  .\nexus.ps1 ask "..."      ask the agents a business question'
            Write-Host "                            (results are saved in logs\agent_runs.jsonl)"
            Write-Host "  .\nexus.ps1 detect         run the analyst detectors and score them vs the planted problems"
            Write-Host "  .\nexus.ps1 report         build the Arabic executive report (reports\*.html)"
            Write-Host "  .\nexus.ps1 live           live checks (Gemini + SQL vs DAX; open Power BI first)"
            Write-Host "  .\nexus.ps1 backup         back up files + database"
            Write-Host "  .\nexus.ps1 restore-check  prove the latest backup restores (changes nothing)"
        }
    }
} finally {
    Pop-Location
}
