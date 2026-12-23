param([switch]$DeepSeek,[switch]$Dense,[string]$PythonPath)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if ($PythonPath) {
    $python = $PythonPath
    & $python -c "import multipart, pypdf, defusedxml, olefile, pypdfium2, rapidocr_onnxruntime"
    if ($LASTEXITCODE -ne 0) { throw 'Selected environment lacks document dependencies. Run start.ps1 without -PythonPath to use the project environment.' }
} else {
if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) {throw 'Python 3.13 required'}
}
$python = '.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {throw 'Dependency installation failed'}
}
$priorDense = $env:HAI_DENSE
if ($Dense) {
    if (!$PythonPath) {
        & $python -m pip install -r requirements-dense.txt
        if ($LASTEXITCODE -ne 0) { throw 'Cannot install dense encoder dependencies' }
    }
    & $python -c "from knowledge import encoder; encoder()"
    if ($LASTEXITCODE -ne 0) {throw 'Local BGE-M3 or optional dependencies unavailable'}
    $env:HAI_DENSE = '1'
}
if ($DeepSeek) {
    $priorKey = $env:DEEPSEEK_API_KEY
    $secret = Read-Host 'DeepSeek API Key (hidden)' -AsSecureString
    $env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
}
try {
    & $python -m uvicorn app:app --host 127.0.0.1 --port 8000
} finally {
    $env:HAI_DENSE = $priorDense
    if ($DeepSeek) {
        $env:DEEPSEEK_API_KEY = $priorKey
        $secret.Dispose()
    }
}
