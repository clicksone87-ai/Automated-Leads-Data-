[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$PackagePath)
$ErrorActionPreference = 'Stop'
function Run([string]$command, [string[]]$arguments) {
    & $command @arguments
    if ($LASTEXITCODE -ne 0) { throw "$command failed (exit $LASTEXITCODE). See the message above." }
}
try {
    $package = (Resolve-Path -LiteralPath $PackagePath).Path
    $Destination = (Get-Item -LiteralPath $PSScriptRoot).Parent.FullName
    Set-Location -LiteralPath $Destination
    $gitRoot = Run git @('rev-parse','--show-toplevel')
    if ((Get-Item -LiteralPath $gitRoot).FullName -ne $Destination) { throw 'Run setup from a Git clone.' }
    $project = (Split-Path -Leaf $Destination).ToLowerInvariant()
    if ($project -notmatch '^[a-z0-9][a-z0-9_-]*$') { throw 'Use a simple folder name such as LeadSystem.' }
    $engine = Run docker @('info','--format','{{.OSType}}/{{.Architecture}}')
    if ($engine -notmatch '^linux/(x86_64|amd64)$') { throw 'Start Docker Desktop in Linux containers mode on an x64 PC.' }
    $volumes = @(Run docker @('volume','ls','--format','{{.Name}}'))
    $containers = @(Run docker @('ps','-aq','--filter',"label=com.docker.compose.project=$project"))
    $manifestPath = Join-Path $package 'payload.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    $gitDir = Run git @('rev-parse','--absolute-git-dir')
    $lock = [IO.File]::Open((Join-Path $gitDir 'windows-restore.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    $state = Join-Path $gitDir 'windows-restore'
    $identity = (Get-FileHash -LiteralPath $manifestPath).Hash + ' ' + (Run docker @('info','--format','{{.ID}}')) + ' ' + $project
    $identityPath = Join-Path $state 'identity'
    if (Test-Path -LiteralPath $state) {
        if ((Get-Content -LiteralPath $identityPath) -ne $identity) { throw 'The previous restore used another transfer or Docker engine.' }
        if (Test-Path -LiteralPath (Join-Path $state 'complete')) { throw 'This clone has already been restored. Use git pull --ff-only for updates.' }
    } else {
        if (($volumes -contains "${project}_pgdata") -or ($volumes -contains "${project}_prefect-data") -or $containers.Count) {
            throw "Docker already has data or containers for $project. Use a fresh destination."
        }
        $files = @(Run git @('status','--porcelain','--ignored','--untracked-files=all','--','.env','data','backups','secrets','Lead system test report.html','leads-move.zip'))
        if ($files.Count) { throw 'This clone already contains private files or edits in the restore paths.' }
    }
    foreach ($name in 'project.tar','images.tar','pgdata.tar.gz','prefect.tar.gz') {
        Write-Host "Checking $name ..."
        $file = Get-Item -LiteralPath (Join-Path $package $name)
        if ($file.Length -ne $manifest.$name.bytes -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $manifest.$name.sha256) {
            throw "Copy $name again from the old PC. Its checksum or length differs."
        }
    }
    if (!(Test-Path -LiteralPath $state)) {
        New-Item -ItemType Directory -Path $state | Out-Null
        Set-Content -LiteralPath $identityPath -Value $identity -Encoding Ascii
    }
    $dbImage = 'postgis/postgis:16-3.4'
    $appImage = 'lead-automation-worker:latest'
    $installedImages = @(Run docker @('image','ls','--format','{{.Repository}}:{{.Tag}}'))
    foreach ($image in $dbImage,$appImage) {
        if ($installedImages -contains $image) {
            $id = Run docker @('image','inspect','--format','{{.Id}}',$image)
            if ($id -ne $manifest.images.$image) { throw "A different image already uses $image. Use a clean Docker engine." }
        }
    }
    if ($installedImages -notcontains $dbImage -or $installedImages -notcontains $appImage) {
        Write-Host 'Loading the original PostgreSQL and application images ...'
        Run docker @('image','load','--input',(Join-Path $package 'images.tar'))
    }
    foreach ($image in $dbImage,$appImage) {
        $id = Run docker @('image','inspect','--format','{{.Id}}',$image)
        if ($id -ne $manifest.images.$image) { throw "Unexpected image for $image after load." }
    }
    $privateDone = Join-Path $state 'private-files'
    if (!(Test-Path -LiteralPath $privateDone)) {
        Write-Host 'Restoring private settings, data and backups into the GitHub checkout ...'
        $extract = @('-xf',(Join-Path $package 'project.tar'),'-C',$Destination)
        foreach ($tracked in (Run git @('ls-files','--','data','backups','secrets'))) {
            $extract += @('--exclude',('./' + $tracked))
        }
        Run tar.exe ($extract + @('./.env','./data','./backups','./secrets','./Lead system test report.html','./leads-move.zip'))
        Set-Content -LiteralPath $privateDone -Value 'ok'
    }
    $compose = @('compose','-p',$project)
    Run docker ($compose + @('create','--no-recreate','--no-build','--pull','never','db','prefect-server','app'))
    foreach ($entry in @(@('pgdata','pgdata.tar.gz'),@('prefect-data','prefect.tar.gz'))) {
        $volume = $project + '_' + $entry[0]
        $done = Join-Path $state $entry[0]
        if (Test-Path -LiteralPath $done) { continue }
        if (@(Run docker @('ps','-q','--filter',"volume=$volume")).Count) { throw "Stop the services using $volume before resuming." }
        Write-Host "Restoring $volume ..."
        Run docker @('run','--rm','--network','none','--mount',"type=bind,source=$package,target=/package,readonly",'--mount',"type=volume,source=$volume,target=/destination",'--entrypoint','tar',$dbImage,'-C','/destination','-xzpf',('/package/' + $entry[1]))
        Set-Content -LiteralPath $done -Value 'ok'
    }
    $sqlite = "import sqlite3,sys; db=sqlite3.connect('/snapshot/prefect.db'); result=db.execute('PRAGMA integrity_check').fetchone()[0]; print('Prefect integrity:',result); sys.exit(result!='ok')"
    Run docker @('run','--rm','--network','none','--mount',"type=volume,source=${project}_prefect-data,target=/snapshot",'--entrypoint','python',$appImage,'-c',$sqlite)
    Run docker ($compose + @('up','-d','--wait','--wait-timeout','240','--no-build','--pull','never','db','app'))
    $query = 'SELECT (SELECT count(*) FROM public.leads), (SELECT count(*) FROM public.outreach), (SELECT count(*) FROM public.suppression);'
    $counts = Run docker ($compose + @('exec','-T','db','psql','-XAt','-v','ON_ERROR_STOP=1','-U','leads','-d','leads','-c',$query))
    if ($counts -notmatch '^\d+\|\d+\|\d+$' -or $counts -match '^0\|') { throw 'Unexpected database counts.' }
    if ($manifest.counts -and $counts -ne $manifest.counts) { throw "Restored counts differ from the tested snapshot: $counts" }
    Write-Host "Rows (leads | outreach | suppression): $counts"
    $binding = Run docker ($compose + @('port','app','3300'))
    $address = 'http://' + $binding.Trim() + '/'
    $ready = $false
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        try { $page = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri $address; $ready = $page.Content.Contains('<title>Lead Automation</title>') } catch {}
        if ($ready) { break }
        Start-Sleep 2
    }
    if (-not $ready) { throw "Dashboard startup check failed at $address." }
    Write-Host "Preview ready at $address"
    Set-Content -LiteralPath (Join-Path $state 'complete') -Value 'ok'
    Write-Host "After checking the dashboard and keeping the old workers stopped, run these commands in CMD:"
    Write-Host ('cd /d "' + $Destination + '"')
    Write-Host 'docker compose up -d --build'
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
}
