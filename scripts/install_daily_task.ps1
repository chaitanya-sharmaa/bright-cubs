param(
    [int]$Hour = 8,
    [int]$Minute = 0,
    [string]$TaskName = "BrightCubsLearningDailyVideo"
)

$ProjectDir = Split-Path -Parent $PSScriptRoot
$UvPath = (Get-Command uv -ErrorAction Stop).Source
$TimeStr = "{0:D2}:{1:D2}" -f $Hour, $Minute

$Action = New-ScheduledTaskAction `
    -Execute $UvPath `
    -Argument "run python run.py --generate-now" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -Daily -At $TimeStr
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Automatically generates and uploads a daily 30-minute kids learning, poem, and story video for Bright Cubs Learning." `
    -Force

Write-Host "Scheduled task '$TaskName' registered to run daily at $TimeStr." -ForegroundColor Green
Write-Host "You can test or edit it anytime in Windows Task Scheduler."
