param(
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$TaskName = 'NgheTinhDashboard-DailyBackup',
    [string]$At = '08:00',
    [string]$RailwayProjectId,
    [string]$RailwayEnvironmentId,
    [string]$RailwayServiceId,
    [string]$DashboardHost
)
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath $ProjectRoot).Path
$destination = Join-Path $project 'backend\.data\backups\automatic'
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'backend'
$runner = Join-Path $destination 'runner\backup_job.py'
$python = Join-Path $project '.venv-audit\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Missing .venv-audit Python runtime.' }
$description = 'Daily verified SQLite online backup from Railway. Runs while this Windows account is signed in; catches up after a missed schedule. Keeps 30 managed copies; no database restore.'
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing -and $existing.Description -ne $description) { throw 'Task name already exists and is not owned by this installer.' }
if ($existing.State -eq 'Running') { throw 'Backup is running.' }
$configPath = Join-Path $destination 'job-config.json'
if (Test-Path -LiteralPath $configPath) {
    $previous = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if (!$RailwayProjectId) { $RailwayProjectId = $previous.project }
    if (!$RailwayServiceId) { $RailwayServiceId = $previous.service }
    if (!$RailwayEnvironmentId) { $RailwayEnvironmentId = $previous.environment }
    if (!$DashboardHost) { $DashboardHost = $previous.dashboard_host }
}
foreach ($id in @($RailwayProjectId, $RailwayServiceId, $RailwayEnvironmentId)) {
    if (!$id -or ([guid]$id -eq [guid]::Empty)) { throw 'Specify the current Railway project, service and environment IDs.' }
}
if ($DashboardHost -cnotmatch '^[a-z0-9-]+\.up\.railway\.app$') { throw 'Specify DashboardHost as the production Railway hostname without https or path.' }
$npx = (Get-Command npx.cmd -ErrorAction Stop).Source
$null = New-Item -ItemType Directory -Force -Path $destination
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$userSid = $identity.User.Value
# Only the current Windows account, SYSTEM and local administrators may read backups.
& icacls.exe $destination /inheritance:r /grant:r "*${userSid}:(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot secure backup directory.' }
$runnerDir = Split-Path -Parent $runner
$null = New-Item -ItemType Directory -Force -Path $runnerDir
foreach ($file in @('backup_job.py', 'state_backup.py')) {
    Copy-Item -LiteralPath (Join-Path $source $file) -Destination $runnerDir -Force
}
$config = [ordered]@{
    destination = $destination
    npx_path = $npx
    project = $RailwayProjectId
    service = $RailwayServiceId
    environment = $RailwayEnvironmentId
    dashboard_host = $DashboardHost
    include_business = $true
    keep = 30
    schedule_enabled = $false
}
$action = New-ScheduledTaskAction -Execute $python -Argument "-B `"$runner`" --config `"$configPath`"" -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 15)
$null = Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description $description -Force
$task = Get-ScheduledTask -TaskName $TaskName
if ($task.State -eq 'Disabled') { throw 'Task is disabled.' }
$config.schedule_enabled = $true
$config | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
[pscustomobject]@{ TaskName = $TaskName; State = $task.State; DailyAt = $At; Destination = $destination; RequiresSignedInUser = $true }
