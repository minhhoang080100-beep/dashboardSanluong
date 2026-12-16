$ErrorActionPreference = 'Stop'
$previewRoot = Split-Path -Parent $PSScriptRoot
$previewFrontend = Join-Path $previewRoot 'frontend'
$previewVite = Join-Path $previewFrontend 'node_modules/vite/bin/vite.js'
if (-not (Test-Path -LiteralPath $previewVite)) {
    throw 'Frontend dependencies are missing. Run npm ci in frontend first.'
}
$previewPreviousApi = $env:VITE_API_URL
$previewPreviousTarget = $env:DEV_API_PROXY_TARGET
Push-Location -LiteralPath $previewFrontend
try {
    $env:VITE_API_URL = '/api'
    $env:DEV_API_PROXY_TARGET = 'https://dashboardsanluong-production-1761.up.railway.app'
    Write-Host 'Soft UI preview: http://127.0.0.1:5173/soft-ui.html'
    Write-Host 'Real dashboard sign-in. Read-only API proxy. Ctrl+C to stop.'
    & node $previewVite --config vite.preview.config.js --host 127.0.0.1 --port 5173 --strictPort
}
finally {
    $env:VITE_API_URL = $previewPreviousApi
    $env:DEV_API_PROXY_TARGET = $previewPreviousTarget
    Pop-Location
}
