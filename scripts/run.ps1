$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$env:VITAAI_API_PORT = '8013'
$env:VITAAI_MAIL_PORT = '8038'
$env:CLIENT_ORIGIN = 'http://localhost:5173'
$env:VITAAI_API_TARGET = 'http://127.0.0.1:8013'
# Windows PowerShell treats Docker progress on stderr as errors when redirected.
# Use the native exit code to decide whether startup actually failed.
$ErrorActionPreference = 'Continue'
docker compose -p vitaai-supabase-staging -f compose.yaml -f compose.supabase.yaml up -d --build api worker scheduler redis mailpit
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw 'Backend startup failed. Check Docker Desktop and the private .env.' }
Push-Location client
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    $existing = $null
    try { $existing = Invoke-RestMethod 'http://127.0.0.1:5173/api/runtime' -TimeoutSec 3 } catch { }
    if ($existing) {
        if ($existing.agent -eq 'langgraph' -and $existing.database -eq 'supabase' -and $existing.storage -eq 'supabase') {
            Write-Host 'VitaAI is running at http://localhost:5173. Refresh your browser.'
            return
        }
        throw 'Port 5173 is serving another VitaAI runtime. Stop its frontend server first.'
    }
    npm run preview -- --host 127.0.0.1 --port 5173 --strictPort
} finally { Pop-Location }
