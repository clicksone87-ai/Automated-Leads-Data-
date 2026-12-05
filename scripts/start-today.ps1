# Run from an interactive Windows account with access to Docker Desktop.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$docker = (Get-Command docker -CommandType Application | Select-Object -First 1).Source
$zone = [TimeZoneInfo]::FindSystemTimeZoneById('Pakistan Standard Time')
$now = [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $zone)
$midnight = [DateTime]::SpecifyKind($now.Date.AddDays(1), 'Unspecified')
$endUtc = [TimeZoneInfo]::ConvertTimeToUtc($midnight, $zone)
$previousCutoff = $env:WORKER_STOP_AT
try {
    $env:WORKER_STOP_AT = $endUtc.ToString('o')
    & $docker compose --project-directory $project -f "$project/docker-compose.yml" -f "$project/docker-compose.today.yml" --profile automation up -d --no-build --no-deps --wait prefect-server
    if ($LASTEXITCODE) { throw 'The scheduler failed its health check.' }
    & $docker compose --project-directory $project -f "$project/docker-compose.yml" -f "$project/docker-compose.today.yml" --profile automation up -d --no-build --no-deps worker
    if ($LASTEXITCODE) { throw 'The worker failed to start.' }
    Write-Output "Automation started. Scheduled stop at $($midnight.ToString('yyyy-MM-dd HH:mm')) Karachi."
} finally {
    $env:WORKER_STOP_AT = $previousCutoff
}
