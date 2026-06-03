[CmdletBinding()]
param(
    [string]$StoreId = "STORE_BLR_002",
    [string]$ApiHost = "127.0.0.1",
    [int]$ApiPort = 8000,
    [int]$DashboardPort = 3000,
    [string]$EventsPath = "data/events.jsonl",
    [double]$ReplaySpeed = 100,
    [int]$BatchSize = 200,
    [switch]$SkipReplay,
    [switch]$DryRun,
    [string]$PythonExe
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-PythonExecutable {
    param([string]$Candidate)

    if ($Candidate -and (Test-Path -LiteralPath $Candidate)) {
        return (Resolve-Path -LiteralPath $Candidate).Path
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) {
        return $python.Source
    }

    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        return "$($py.Source) -3"
    }

    throw "Python executable not found. Install Python or pass -PythonExe <path>."
}

function Test-PortListening {
    param([int]$Port)

    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return [bool]$conn
}

function Start-DetachedPowerShell {
    param(
        [string]$WorkingDirectory,
        [string]$CommandText,
        [string]$Title
    )

    $psCommand = @"
`$host.UI.RawUI.WindowTitle = '$Title'
Set-Location -LiteralPath '$WorkingDirectory'
$CommandText
"@

    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-Command", $psCommand) | Out-Null
}

function Wait-ForApi {
    param(
        [string]$HealthUrl,
        [int]$TimeoutSeconds = 40
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Method Get -Uri $HealthUrl -TimeoutSec 2
            if ($resp.status -eq "ok") {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }

    return $false
}

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$appDir = Join-Path $projectRoot "app"
$dashboardDir = Join-Path $projectRoot "dashboard"
$eventsFile = Join-Path $projectRoot $EventsPath
$healthUrl = "http://$ApiHost`:$ApiPort/health"
$dashboardUrl = "http://$ApiHost`:$DashboardPort"
$resolvedPython = Resolve-PythonExecutable -Candidate $PythonExe

Write-Host "Project: $projectRoot"
Write-Host "Python:  $resolvedPython"
Write-Host "API:     http://$ApiHost`:$ApiPort"
Write-Host "UI:      $dashboardUrl"

if (-not (Test-PortListening -Port $ApiPort)) {
    $apiCommand = "& $resolvedPython -m uvicorn main:app --host $ApiHost --port $ApiPort"
    if ($DryRun) {
        Write-Host "[DRY-RUN] Start API: $apiCommand"
    }
    else {
        Start-DetachedPowerShell -WorkingDirectory $appDir -CommandText $apiCommand -Title "Store Intelligence API"
    }
}
else {
    Write-Host "API already listening on port $ApiPort"
}

if (-not (Test-PortListening -Port $DashboardPort)) {
    $dashboardCommand = "& $resolvedPython -m http.server $DashboardPort --bind $ApiHost"
    if ($DryRun) {
        Write-Host "[DRY-RUN] Start Dashboard: $dashboardCommand"
    }
    else {
        Start-DetachedPowerShell -WorkingDirectory $dashboardDir -CommandText $dashboardCommand -Title "Store Intelligence Dashboard"
    }
}
else {
    Write-Host "Dashboard already listening on port $DashboardPort"
}

if (-not $DryRun) {
    $ready = Wait-ForApi -HealthUrl $healthUrl
    if (-not $ready) {
        throw "API did not become healthy in time at $healthUrl"
    }
    Write-Host "API is healthy."
}

if (-not $SkipReplay) {
    if (-not (Test-Path -LiteralPath $eventsFile)) {
        throw "Events file not found: $eventsFile"
    }

    $replayCommand = "& $resolvedPython .\pipeline\replay.py --events `"$eventsFile`" --api `"http://$ApiHost`:$ApiPort`" --speed $ReplaySpeed --batch-size $BatchSize"
    if ($DryRun) {
        Write-Host "[DRY-RUN] Replay Events: $replayCommand"
    }
    else {
        Write-Host "Replaying events from $eventsFile ..."
        Invoke-Expression $replayCommand
    }
}
else {
    Write-Host "Skipping replay (-SkipReplay set)."
}

if ($DryRun) {
    Write-Host "[DRY-RUN] Open dashboard: $dashboardUrl"
}
else {
    Start-Process $dashboardUrl | Out-Null
    Write-Host "Dashboard opened at $dashboardUrl"

    try {
        $metrics = Invoke-RestMethod -Method Get -Uri "http://$ApiHost`:$ApiPort/stores/$StoreId/metrics?window_minutes=60"
        Write-Host "Current visitors: $($metrics.unique_visitors), conversion: $([math]::Round($metrics.conversion_rate * 100, 1))%"
    }
    catch {
        Write-Warning "Could not fetch metrics summary after replay."
    }
}
