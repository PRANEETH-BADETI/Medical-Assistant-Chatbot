param([ValidateSet('','local','gemini')][string]$AI = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not $AI) {
    $providerLine = Get-Content -LiteralPath (Join-Path $projectRoot '.env') | Where-Object { $_ -match '^AI_PROVIDER=' } | Select-Object -Last 1
    $configuredProvider = if ($providerLine) { ($providerLine -split '=',2)[1].Trim().Trim('"').Trim("'") } else { '' }
    $AI = if ($configuredProvider -eq 'gemini') { 'gemini' } else { 'local' }
}
$env:VITAAI_API_PORT = '8013'
$env:VITAAI_MAIL_PORT = '8038'
$env:CLIENT_ORIGIN = 'http://localhost:5173'
$env:VITAAI_API_TARGET = 'http://127.0.0.1:8013'
$sourceFiles = @('server/main.py','server/foundation/health_agent.py','server/foundation/document_ai.py','server/foundation/ollama.py')
$sourceHashes = $sourceFiles | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $projectRoot $_) -Algorithm SHA256).Hash.ToLowerInvariant() }
$hasher = [System.Security.Cryptography.SHA256]::Create()
try { $expectedBuild = ([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::ASCII.GetBytes(($sourceHashes -join ''))))).Replace('-','').ToLowerInvariant().Substring(0,12) } finally { $hasher.Dispose() }
if ($AI -eq 'local') {
    & (Join-Path $PSScriptRoot 'start-local-ai.ps1')
    $env:AI_PROVIDER = 'ollama'
    $env:EMBEDDING_PROVIDER = 'local'
    $env:VITAAI_WORKER_CONCURRENCY = '1'
    $env:RAG_MODEL_URL = 'http://host.docker.internal:11435'
} else {
    $embeddingLine = Get-Content -LiteralPath (Join-Path $projectRoot '.env') | Where-Object { $_ -match '^EMBEDDING_PROVIDER=gemini$' }
    $env:EMBEDDING_PROVIDER = if ($embeddingLine) { 'gemini' } else { 'local' }
    if (-not $embeddingLine) { & (Join-Path $PSScriptRoot 'start-local-ai.ps1') -EmbeddingsOnly }
    $env:RAG_MODEL_URL = 'http://host.docker.internal:11435'
    $env:AI_PROVIDER = 'gemini'
    $env:VITAAI_WORKER_CONCURRENCY = '2'
    Write-Host 'Gemini profile selected. Spending limits follow AI_SPENDING_CAP_ENABLED in the private .env.'
}
# Windows PowerShell treats Docker progress on stderr as errors when redirected.
# Use the native exit code to decide whether startup actually failed.
$ErrorActionPreference = 'Continue'
docker compose -p vitaai-supabase-staging -f compose.yaml -f compose.supabase.yaml up -d --build api worker scheduler redis mailpit
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw 'Backend startup failed. Check Docker Desktop and the private .env.' }
$ready = $false
for ($attempt=0; $attempt -lt 20; $attempt++) {
    try {
        $ready = (Invoke-RestMethod 'http://127.0.0.1:8013/ready' -TimeoutSec 2).status -eq 'ready'
        if ($ready) { break }
    } catch { }
    Start-Sleep -Seconds 1
}
if (-not $ready) { throw 'Backend dependencies did not become ready. Check Docker logs before starting the frontend.' }
Push-Location client
try {
    $ErrorActionPreference = 'Continue'
    npm run build
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    $existing = $null
    try { $existing = Invoke-RestMethod 'http://127.0.0.1:5173/api/runtime' -TimeoutSec 3 } catch { }
    if ($existing) {
        if ($existing.build -eq $expectedBuild -and $existing.agent -eq 'langgraph' -and $existing.database -eq 'supabase' -and $existing.storage -eq 'supabase' -and $existing.provider -eq $env:AI_PROVIDER) {
            Write-Host 'VitaAI is running at http://localhost:5173. Refresh your browser.'
            return
        }
        throw 'Port 5173 is serving a different VitaAI build or provider. Stop its frontend server and rerun this command.'
    }
    $ErrorActionPreference = 'Continue'
    npm run preview -- --host 127.0.0.1 --port 5173 --strictPort
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -ne 0) { throw 'Frontend preview failed to start.' }
} finally { Pop-Location }
