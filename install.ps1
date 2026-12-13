<#
.SYNOPSIS
    Installs Relay AI v3.0 dependencies and registers the global `relay` PowerShell command.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = $PSScriptRoot
if (-not $RepoRoot) {
    $RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
}

$RelayPy = Join-Path $RepoRoot "relay.py"
$RequirementsPath = Join-Path $RepoRoot "requirements.txt"

if (-not (Test-Path -LiteralPath $RelayPy)) {
    Write-Error "Could not find relay.py at '$RelayPy'."
    exit 1
}

if (-not (Test-Path -LiteralPath $RequirementsPath)) {
    Write-Error "Could not find requirements.txt at '$RequirementsPath'."
    exit 1
}

# Locate Python
$PythonExe = $null
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCmd) {
    $PythonExe = $pythonCmd.Source
} else {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $PythonExe = $pyCmd.Source
    }
}

if (-not $PythonExe) {
    Write-Error "Python was not found on PATH. Please install Python 3.10+ and try again."
    exit 1
}

Write-Host "Using Python: $PythonExe" -ForegroundColor Cyan
Write-Host "Installing Relay AI v3.0 dependencies..." -ForegroundColor Cyan

& $PythonExe -m pip install --upgrade -r $RequirementsPath
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to install Python dependencies from '$RequirementsPath' (exit code $LASTEXITCODE)."
    exit $LASTEXITCODE
}

# Ensure PowerShell profile directory and file exist
$ProfileDir = Split-Path -Parent $PROFILE
if ($ProfileDir -and -not (Test-Path -LiteralPath $ProfileDir)) {
    New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
}
if (-not (Test-Path -LiteralPath $PROFILE)) {
    New-Item -ItemType File -Force -Path $PROFILE | Out-Null
}

$StartMarker = "# >>> Relay AI CLI >>>"
$EndMarker = "# <<< Relay AI CLI <<<"
$EscapedRelayPy = $RelayPy.Replace('"', '`"')
$EscapedPythonExe = $PythonExe.Replace('"', '`"')

$FunctionBlock = @"
$StartMarker
function relay {
    & "$EscapedPythonExe" -u "$EscapedRelayPy" @args
}
$EndMarker
"@

$ExistingProfile = Get-Content -LiteralPath $PROFILE -Raw -ErrorAction SilentlyContinue
if ($null -eq $ExistingProfile) {
    $ExistingProfile = ""
}

$MarkerPattern = "(?s)$([regex]::Escape($StartMarker)).*?$([regex]::Escape($EndMarker))"
if ($ExistingProfile -match $MarkerPattern) {
    $UpdatedProfile = [regex]::Replace($ExistingProfile, $MarkerPattern, $FunctionBlock)
    Set-Content -LiteralPath $PROFILE -Value $UpdatedProfile -Encoding UTF8
    Write-Host "[OK] Updated existing 'relay' command in PowerShell profile: $PROFILE" -ForegroundColor Green
} elseif ($ExistingProfile -match "(?m)^\s*function\s+relay\b") {
    Write-Host "[OK] A 'relay' function is already defined in PowerShell profile: $PROFILE" -ForegroundColor Yellow
} else {
    $Prefix = ""
    if ($ExistingProfile.Length -gt 0 -and -not $ExistingProfile.EndsWith("`n")) {
        $Prefix = "`r`n"
    }
    Add-Content -LiteralPath $PROFILE -Value ($Prefix + "`r`n" + $FunctionBlock) -Encoding UTF8
    Write-Host "[OK] Registered global 'relay' command in PowerShell profile: $PROFILE" -ForegroundColor Green
}

Write-Host "Installation complete! Open a new PowerShell window (or reload your profile) and run 'relay'." -ForegroundColor Green
