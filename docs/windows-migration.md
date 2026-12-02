# Set up a replacement Windows laptop

Use this procedure with the desktop transfer kit containing `payload.json`, `project.tar`, `images.tar`, `pgdata.tar.gz` and `prefect.tar.gz`. Copy the complete kit to a private NTFS or exFAT drive. Keep the old project's workers stopped during the switch. Allow about 50 GB of free space on the new Windows 11 x64 PC for this snapshot and setup.

## Install the tools

Open Command Prompt as administrator and run:

```bat
wsl --install --no-distribution
```

Restart Windows, open an administrator Command Prompt again and run:

```bat
wsl --update
winget install --id Git.Git -e --source winget
winget install --id Docker.DockerDesktop -e --source winget
```

If Windows cannot find winget, install **App Installer** from Microsoft Store. Open Docker Desktop from Start, choose the WSL 2 backend and wait for the engine. In a new normal Command Prompt, verify that `docker version` shows both Client and Server. Docker includes Compose. The images provide PostgreSQL, Python and Chromium. [WSL commands](https://learn.microsoft.com/en-us/windows/wsl/basic-commands) · [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) · [Git for Windows](https://git-scm.com/install/windows).

## Clone the code and restore the private data once

Substitute the drive letter and folder containing your transfer kit. Run from your normal Windows account:

```bat
cd /d "%USERPROFILE%"
git clone --branch main https://github.com/clicksone87-ai/Automated-Leads-Data-.git LeadSystem
cd /d "%USERPROFILE%\LeadSystem"
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\restore-windows.ps1" -PackagePath "E:\Lead-System-Transfer-20261202"
```

The restore verifies the kit checksums, takes application source and tracked configuration from this Git checkout, extracts private settings and data, and restores the PostgreSQL and Prefect volumes. The dashboard preview uses the saved runtime image. Wait for **Preview ready**, then open the dashboard:

```bat
start "" http://localhost:3300
```

Check the reported row counts and review familiar leads and drafts. If a restore was interrupted, rerun the same PowerShell command from the same checkout with the same kit and Docker engine.

If the dashboard reports a lost database connection during the first summary on a small Docker engine, the following settings worked in the desktop rehearsal. Apply them on the new laptop if you encounter that error, restart the app, then allow the summary to finish:

```bat
docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U leads -d leads -c "ALTER DATABASE leads SET max_parallel_workers_per_gather = 0" -c "ALTER DATABASE leads SET jit = off"
docker compose restart app
```

## Start the system from GitHub source

With the previous laptop's workers stopped, run on the new laptop:

```bat
cd /d "%USERPROFILE%\LeadSystem"
docker compose up -d --build
docker compose ps
```

Check that db, app, prefect-server, worker, checker and backup are running. The dashboard is at http://localhost:3300 and Prefect is at http://localhost:4200.

## Get future updates

Commit your own source edits before pulling. From the same checkout run:

```bat
cd /d "%USERPROFILE%\LeadSystem"
git pull --ff-only origin main && docker compose up -d --build
```

Keep using the same project directory so Compose reuses the restored volumes. Follow the release instructions for any future schema migrations. Keep the transfer archives and real `.env` private.
