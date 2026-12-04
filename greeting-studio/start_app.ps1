# Turns the background app back on after stop_app.ps1 (or just restarts it).
#   powershell -ExecutionPolicy Bypass -File start_app.ps1

$taskName = "GreetingStudioAutoStart"
. (Join-Path $PSScriptRoot "app_process.ps1")

if (-not (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) {
    Write-Host "Auto-start isn't installed. Run install_autostart.ps1 (as Administrator) first." -ForegroundColor Yellow
    exit 1
}
# Re-enabling only matters after stop_app.ps1 disabled the task, and it needs
# Administrator (the task was installed as Administrator). A plain restart
# after `git pull` doesn't need it, so don't try (and fail) when it's enabled.
$task = Get-ScheduledTask -TaskName $taskName
if ($task.State -eq "Disabled") {
    try {
        Enable-ScheduledTask -TaskName $taskName -ErrorAction Stop | Out-Null
    } catch {
        Write-Host "Auto-start is turned off and turning it back on needs Administrator." -ForegroundColor Yellow
        Write-Host "Right-click PowerShell -> 'Run as administrator', then run start_app.ps1 again."
        exit 1
    }
}
Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Stop-GreetingStudio
try {
    Start-ScheduledTask -TaskName $taskName -ErrorAction Stop
} catch {
    Write-Host "Couldn't start the auto-start task ($($_.Exception.Message))." -ForegroundColor Yellow
    Write-Host "Run this script from PowerShell opened as Administrator."
    exit 1
}

Write-Host "Starting... checking in 45 seconds."
Start-Sleep -Seconds 45
if (Test-GreetingStudio) {
    Write-Host "Running - open http://127.0.0.1:8321" -ForegroundColor Green
} else {
    Write-Host "Not answering yet. Give it another minute, then check app_error.log." -ForegroundColor Yellow
}
