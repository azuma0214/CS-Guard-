# Windows PowerShell 5.1 / PowerShell 7
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8000,
    [string]$Python,
    [switch]$RunTests,
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$exe = Join-Path (Split-Path -Parent $PSScriptRoot) '.venv\Scripts\python.exe'
$options = @()
if (-not $Python) {
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        $Python = $exe
    } elseif (Get-Command py.exe -ErrorAction SilentlyContinue) {
        $Python = 'py.exe'
        $options = @('-3.12')
    } else {
        $Python = 'python.exe'
    }
}
$options += @((Join-Path $PSScriptRoot 'local_api.py'), '--port', $Port)
if ($RunTests) { $options += '--run-tests' }
if ($CheckOnly) { $options += '--check-only' }
& $Python @options
if ($LASTEXITCODE) { throw 'Local setup or API startup failed. See the error above.' }
