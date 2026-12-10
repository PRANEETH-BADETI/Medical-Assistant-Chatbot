param([switch]$EmbeddingsOnly)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$localUrl = 'http://127.0.0.1:11435'
$tags = $null
try { $tags = Invoke-RestMethod "$localUrl/api/tags" -TimeoutSec 3 } catch { }
if (-not $tags) {
    $portable = Join-Path $projectRoot 'docs/private/ollama-v0.40.21/runtime/ollama.exe'
    $installed = Join-Path $env:LOCALAPPDATA 'Programs/Ollama/ollama.exe'
    $executable = if (Test-Path -LiteralPath $portable) { $portable } elseif (Test-Path -LiteralPath $installed) { $installed } else { $null }
    if (-not $executable) { throw 'Install Ollama from https://ollama.com/download before starting local AI.' }
    $privateFolder = Join-Path $projectRoot 'docs/private'
    New-Item -ItemType Directory -Path $privateFolder -Force | Out-Null
    $env:OLLAMA_HOST = '127.0.0.1:11435'
    $env:OLLAMA_MODELS = Join-Path $privateFolder 'day3-models'
    $env:OLLAMA_NO_CLOUD = '1'
    $env:OLLAMA_NUM_PARALLEL = '1'
    $env:OLLAMA_MAX_LOADED_MODELS = '2'
    Start-Process -FilePath $executable -ArgumentList 'serve' -WindowStyle Hidden -RedirectStandardOutput (Join-Path $privateFolder 'ollama-start.log') -RedirectStandardError (Join-Path $privateFolder 'ollama-start-error.log')
    for ($attempt=0; $attempt -lt 10; $attempt++) {
        try { $tags = Invoke-RestMethod "$localUrl/api/tags" -TimeoutSec 2; break } catch { Start-Sleep -Seconds 1 }
    }
}
if (-not $tags) { throw 'Local AI could not start on port 11435. Check docs/private/ollama-start-error.log.' }
$model = if ($EmbeddingsOnly) { 'all-minilm:22m' } else { 'gemma3:4b' }
$modelSetting = if ($EmbeddingsOnly) { '^SEMANTIC_MODEL=' } else { '^OLLAMA_CHAT_MODEL=' }
$modelLine = Get-Content -LiteralPath (Join-Path $projectRoot '.env') | Where-Object { $_ -match $modelSetting } | Select-Object -Last 1
if ($modelLine) { $model = ($modelLine -split '=',2)[1].Trim().Trim('"').Trim("'") }
if (-not ($tags.models | Where-Object name -EQ $model)) {
    throw "Local model $model is not installed. Set OLLAMA_HOST=127.0.0.1:11435 in your terminal and run ollama pull $model once. No cloud fallback will run."
}
$installedModel = $tags.models | Where-Object name -EQ $model | Select-Object -First 1
if ($installedModel.remote_host -or $installedModel.remote_model -or $model -match 'cloud') { throw 'Choose local model weights. Cloud models are disabled in the local profile.' }
if ($EmbeddingsOnly) {
    $embedBody = @{model=$model;input=@('VitaAI startup')} | ConvertTo-Json -Depth 3
    $embedded = Invoke-RestMethod "$localUrl/api/embed" -Method Post -ContentType 'application/json' -Body $embedBody -TimeoutSec 60
    if ($embedded.embeddings[0].Count -ne 384) { throw 'The existing index requires 384-dimensional embeddings.' }
    Write-Host "Local embeddings ready: $model. Generation remains on the selected cloud provider."
    return
}
Write-Host 'Warming local AI. The first CPU load can take a few minutes...'
$warmBody = @{model=$model;stream=$false;keep_alive='30m';options=@{num_ctx=8192}} | ConvertTo-Json -Depth 3
$warm = Invoke-RestMethod "$localUrl/api/generate" -Method Post -ContentType 'application/json' -Body $warmBody -TimeoutSec 240
if (-not $warm.done) { throw 'Local model did not finish loading.' }
Write-Host "Local AI ready: $model (no paid API calls)."
