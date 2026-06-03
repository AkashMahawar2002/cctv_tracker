[CmdletBinding()]
param(
    [int]$ApiPort = 8000,
    [int]$DashboardPort = 3000,
    [switch]$IncludeNonPython,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-ListeningPids {
    param([int]$Port)

    $connections = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $connections) {
        return @()
    }

    return $connections | Select-Object -ExpandProperty OwningProcess -Unique
}

function Stop-Pids {
    param(
        [int[]]$Pids,
        [string]$Label
    )

    if (-not $Pids -or $Pids.Count -eq 0) {
        Write-Host "${Label}: no listening process found."
        return
    }

    foreach ($processId in $Pids) {
        try {
            $proc = Get-Process -Id $processId -ErrorAction Stop
            if ($DryRun) {
                Write-Host "[DRY-RUN] Would stop $Label PID=$processId ($($proc.ProcessName))"
            }
            else {
                Stop-Process -Id $processId -Force -ErrorAction Stop
                Write-Host "Stopped $Label PID=$processId ($($proc.ProcessName))"
            }
        }
        catch {
            Write-Warning "Failed to stop $Label PID=$processId. $($_.Exception.Message)"
        }
    }
}

function Select-StopCandidates {
    param(
        [int[]]$Pids,
        [string]$Label
    )

    $selected = @()
    foreach ($processId in $Pids) {
        try {
            $proc = Get-Process -Id $processId -ErrorAction Stop
            $wmi = Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
            $cmd = if ($wmi -and $wmi.CommandLine) { $wmi.CommandLine } else { "" }

            $isPythonName = $proc.ProcessName -like "python*"
            $isDemoCmd = ($cmd -like "*uvicorn*main:app*") -or ($cmd -like "*http.server* $DashboardPort*")

            if ($IncludeNonPython -or $isPythonName -or $isDemoCmd) {
                $selected += $processId
            }
            else {
                Write-Host ("Skipping {0} PID={1} ({2}) - not a local Python demo process." -f $Label, $processId, $proc.ProcessName)
            }
        }
        catch {
            Write-Warning ("Could not inspect {0} PID={1}. {2}" -f $Label, $processId, $_.Exception.Message)
        }
    }

    return $selected | Select-Object -Unique
}

Write-Host "Stopping local demo services..."
Write-Host "API port: $ApiPort"
Write-Host "Dashboard port: $DashboardPort"

$apiPids = Get-ListeningPids -Port $ApiPort
$dashboardPids = Get-ListeningPids -Port $DashboardPort

$apiTargets = Select-StopCandidates -Pids $apiPids -Label "API"
$dashboardTargets = Select-StopCandidates -Pids $dashboardPids -Label "Dashboard"

Stop-Pids -Pids $apiTargets -Label "API"
Stop-Pids -Pids $dashboardTargets -Label "Dashboard"

if ($DryRun) {
    Write-Host "Dry-run complete."
}
else {
    Write-Host "Stop complete."
}
