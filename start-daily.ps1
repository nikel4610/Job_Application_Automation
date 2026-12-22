$ErrorActionPreference='Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:Path="$PWD\data\node-runtime\node_modules\node-win-x64\bin;$env:Path"
# Use init activation so the login catch-up trigger fires on each start.
$env:N8N_USE_WORKFLOW_PUBLICATION_SERVICE='false'
$env:N8N_USER_FOLDER="$PWD\data\n8n-home"
$env:N8N_LISTEN_ADDRESS='127.0.0.1'
$env:N8N_HOST='127.0.0.1'
$env:N8N_PORT='18762'
$env:N8N_RUNNERS_BROKER_PORT='18763'
$env:N8N_DIAGNOSTICS_ENABLED='false'
$env:N8N_VERSION_NOTIFICATIONS_ENABLED='false'
$env:N8N_TEMPLATES_ENABLED='false'
$env:GENERIC_TIMEZONE='Asia/Seoul'
$cli='data/n8n-runtime/node_modules/n8n/bin/n8n'

$python = Join-Path $PWD '.venv\Scripts\python.exe'
$node = Join-Path $PWD 'data\node-runtime\node_modules\node-win-x64\bin\node.exe'
$mutex = [Threading.Mutex]::new($false, 'Local\JobDailyWorkflow01')
if (-not $mutex.WaitOne(0)) { exit }
try {
    foreach ($port in 18761,18762,18763) {
        if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
            throw "Local port $port is busy."
        }
    }
    $api = Start-Process -FilePath $python -ArgumentList '-X utf8 -m uvicorn src.api:app --host 127.0.0.1 --port 18761' -NoNewWindow -PassThru -RedirectStandardOutput data/api.log -RedirectStandardError data/api-error.log
    for ($i=0; $i -lt 30; $i++) {
        if ($api.HasExited) { throw 'API failed to start' }
        try {
            $spec = Invoke-RestMethod -Uri 'http://127.0.0.1:18761/openapi.json' -TimeoutSec 2
            if ($spec.paths.'/daily/{action}') { break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if ($i -eq 30) { throw 'API readiness timeout' }
    $server = Start-Process -FilePath $node -ArgumentList "$cli start" -PassThru -NoNewWindow -RedirectStandardOutput data/n8n.log -RedirectStandardError data/n8n-error.log
    while (-not $server.HasExited -and -not $api.HasExited) { Start-Sleep -Seconds 10 }
    throw 'Daily service exited'
} catch {
    Add-Content data/launcher.log "$(Get-Date -Format o) $_"
    throw
} finally {
    foreach ($process in $server,$api) {
        if ($process -and -not $process.HasExited) { $process.Kill() }
    }
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
