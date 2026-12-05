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

Open the dashboard on this computer. Overview reads transactionally maintained database totals and current outreach records. [Dashboard](http://localhost:3300)

## Use the dashboard

- **All Leads and the website queues** show remaining contactable businesses. A successful mailbox draft, prepared WhatsApp message or confirmed send removes that business from remaining work. A business counts once across channels and stages. Local AI copy and failed drafts have no effect.
- **Email Drafts** shows tracked drafts confirmed in the owning Gmail account. **Sent Emails** shows mailbox-confirmed sends. Read-only synchronization reconciles externally deleted drafts and returns eligible businesses to review. Opening a sample draft with no recipient in Gmail has no effect on the lead database.
- **Phone Leads** requires a usable number and recorded channel permission. Review and edit the text before opening WhatsApp. Confirm contact manually after actually sending. The prepared and contacted sections preserve that distinction.
- **Recycle Bin** retains deliberately deleted businesses for 72 hours from the recorded deletion time. Restore recovers the previous stage. Permanent removal clears business details and retains stable exclusion keys and communication history. Legacy archives have no automatic expiry.
- **Overview** distinguishes original, remaining and uniquely processed businesses. Its monthly workload uses 24 six-hour days and the configured daily goals. Goal zero means that a workload has yet to be configured.
- The primary mailbox reuses its private Google credentials. Four additional slots, provider preferences, the fourteen-service catalog, fixed USD 100 price, country rotation, and independent 45-day collection and refresh controls remain available in the backend. [Configuration and recovery](docs/server-setup.md)

## Run the worker and scheduler

On Windows, run `.\scripts\start-today.ps1` from an account that can use Docker Desktop. The script starts Prefect and its worker, gives both containers a Karachi midnight deadline and disables automatic restarts for the dated session. Review scheduled runs in Prefect. [Prefect](http://localhost:4200)

For an ongoing session, run `docker compose --profile automation up -d prefect-server worker`. The saved job switches govern actual processing. Stop both with `docker compose --profile automation stop worker prefect-server`. Dashboard and database operation are independent.

## Development and recovery

Use Python 3.12 and `uv sync --group dev`. Run `uv run ruff check src tests` and `uv run mypy src`. Full integration tests recreate their tables. Set `TEST_DATABASE_URL` and `DATABASE_URL` to a disposable PostGIS database ending in `_test` before running `uv run pytest`. Keep production credentials outside the test environment.

Read the setup and recovery instructions before changing a live deployment. [Setup and rollback](docs/server-setup.md) · [Operational runbook](docs/runbook.md) · [Windows migration](docs/windows-migration.md)

## Attribution

CSV exports include the project's attribution for Overture Maps Foundation, Foursquare Open Source Places and OpenStreetMap contributors. Source-specific collection restrictions are configured in the existing collectors.
