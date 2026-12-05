# Clicksone lead workspace

Local business research, contact review, proposal preparation and mailbox tracking. On the Windows laptop, edit, commit and run Docker Compose from `D:\Automated Lead Data\LeadSystem`. The sibling `lead-automation` is an earlier checkout. The dated transfer folder is a recovery copy. The live records reside in the Compose PostgreSQL volume.

## Start the dashboard

Run these commands from the project directory. On a fresh installation, first copy `.env.example` to `.env` and configure private credentials and storage. Keep an existing installation's environment and volume.

```powershell
docker compose up -d db
docker compose build app
docker compose run --rm --no-deps app alembic upgrade head
docker compose up -d --no-deps app
```

Open the dashboard on this computer. On a fresh database, use Settings → Refresh database statistics to build the first snapshot. Large installations can take several minutes. [Dashboard](http://localhost:3300)

## Operate the workspace

- **All Leads** lists active businesses with a usable contact. Use the website queues and country filters to select opportunities. Open a business to review its assessment, source, contact permission and history.
- **Email Accounts** has five independent slots. Save each address and provider first. For Google, select Connect Google account and authorize the displayed address using a private desktop OAuth client. For TLS IMAP, configure the slot's private file. The setup guide covers both methods. Set each mailbox's draft, inventory and operating limits before enabling it.
- **Settings** holds the daily email and phone goals and the confirmed free provider order. Confirm the account's free billing arrangement before entering its name. Groq, Gemini and free OpenRouter routes are supported. An exhausted provider can yield to the next configured provider. Goals start at zero.
- **Company and service catalog** contains fourteen services. The initial fixed price is USD 100 per agreed service. Edit the price, portfolio links and catalog in Settings. The shipped defaults live in `config/campaign.json`. An operator save creates a private `data/campaign.json` override.
- **Automation** has separate switches for collection, refresh, website checks, AI preparation, mailbox drafts, sent sync and reply sync. The dispatcher checks once per minute. Collection and refresh use the last successful run plus the configurable 45-day interval. Pausing stops admission of new work. A running operation can finish.
- **Phone Leads** supports channel-specific permission, message review, copy, opening WhatsApp, and manual contact and reply confirmation. Opening a chat does not record a send. Email activity uses confirmed mailbox events. Country rotation persists between sessions.
- **Deleted Leads** retains archived businesses and history. Known source identities are excluded from later import. The cleanup preview and its explicit confirmation are separate operations.
- **Statistics** use saved database snapshots. Activity and the scheduler heartbeat update separately. Monthly planning uses 24 days of six hours. The remaining workload uses your configured goals.

## Run the worker and scheduler

On Windows, run `.\scripts\start-today.ps1` from an account that can use Docker Desktop. The script starts Prefect and its worker, gives both containers a Karachi midnight deadline and disables automatic restarts for the dated session. Review the heartbeat in Automation or the runs in Prefect. [Prefect](http://localhost:4200)

For an ongoing session, run `docker compose --profile automation up -d prefect-server worker`. The saved job switches govern actual processing. Stop both with `docker compose --profile automation stop worker prefect-server`. Dashboard and database operation are independent.

## Development and recovery

Use Python 3.12 and `uv sync --group dev`. Run `uv run ruff check src tests` and `uv run mypy src`. Full integration tests recreate their tables. Set `TEST_DATABASE_URL` and `DATABASE_URL` to a disposable PostGIS database ending in `_test` before running `uv run pytest`. Keep production credentials outside the test environment.

Read the setup and recovery instructions before changing a live deployment. [Setup and rollback](docs/server-setup.md) · [Operational runbook](docs/runbook.md) · [Windows migration](docs/windows-migration.md)

## Attribution

CSV exports include the project's attribution for Overture Maps Foundation, Foursquare Open Source Places and OpenStreetMap contributors. Source-specific collection restrictions are configured in the existing collectors.
