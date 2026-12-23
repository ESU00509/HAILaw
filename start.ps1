param([switch]$DeepSeek)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) {throw 'Python 3.13 required'}
}
$python = '.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {throw 'Dependency installation failed'}
if ($DeepSeek) {
    $priorKey = $env:DEEPSEEK_API_KEY
    $secret = Read-Host 'DeepSeek API Key (hidden)' -AsSecureString
    $env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
}
try {
    & $python -m uvicorn app:app --host 127.0.0.1 --port 8000
} finally {
    if ($DeepSeek) {
        $env:DEEPSEEK_API_KEY = $priorKey
        $secret.Dispose()
    }
}
