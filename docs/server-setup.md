# Setup and recovery

Use Docker Engine with Compose v2 and the amd64 PostGIS image. Keep the dashboard and Prefect ports bound to loopback. For a remote machine, use an SSH tunnel to access those ports. Keep the database, backups and source downloads on persistent storage with enough space for full-data indexes and imports.

## Installation

Use the repository's README startup sequence for the database, migrations and dashboard. Maintain the same Compose project name when upgrading an existing installation so it opens the same volume. Keep `.env`, `secrets/`, `data/` and `backups/` private. Allow the dashboard container user to write its data and secrets directories. The worker only needs read access to credentials.

On a large upgraded database, run the following statement once after applying the indexes. It gives PostgreSQL the distribution of the newly added columns before serving interactive queries.

```sql
ANALYZE leads (email_permission, whatsapp_permission, assessment_source, status, country_iso2, website_status);
```

## Mailbox and backend settings

The primary Gmail account supports the existing private `GMAIL_ACCOUNT`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REFRESH_TOKEN` settings. A verified private primary-slot token takes precedence when present. When a configured primary is first initialized, its quotas inherit the existing account limits. Keep independent limits for any additional slot. The four additional slots can remain unused.

The local application keeps its configuration endpoints for operators. `/api/accounts` returns the slots and their sync state. `/api/workspace` returns scheduling preferences, `/api/preferences` updates them, and `/api/profile` updates the catalog override. Local mutations require the dashboard's request header. These controls are outside the everyday sidebar.

With sent synchronization enabled, the dashboard checks the Gmail inventory about every five minutes while running. The worker also reconciles enabled accounts. An unsuccessful connection preserves the last successful state and records an account error. Only Gmail-confirmed, unsent drafts appear in Email Drafts. Unrelated manual or demonstration drafts stay in Gmail. Review current provider allowances before setting account budgets. [Google Workspace limits](https://support.google.com/a/answer/166852)

To enable export in jurisdictions requiring an extra postal disclosure, set a verified complete sender address privately in `OUTREACH_POSTAL_ADDRESS`. The backend list `POSTAL_DISCLOSURE_COUNTRIES` defaults to `["US"]`. The export appends the required disclosure separately below the campaign signature. Leave the address blank if it has not been verified. US businesses remain searchable and can be reviewed normally. Operators must verify channel permission and applicable requirements before addressed outreach. [FTC commercial email guidance](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business) · [WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy)

The optional TLS IMAP adapter uses `secrets/imap-N.json` for slot N. Fields are `email`, `host`, `password`, `drafts` and `sent`. The optional `inbox` defaults to INBOX. Keep these private. A Google OAuth callback verifies an account before saving its token.

## Backups and rollback

Keep a tested PostgreSQL backup and copies of your private configuration on protected storage. The optional backup service belongs to the `backup` Compose profile. Operator campaign overrides and mailbox credentials live outside PostgreSQL and require separate backups.

On the December 2026 laptop deployment the pre-upgrade app image was preserved as `lead-automation-worker:baseline-994d7c6`. For application rollback, stop the worker and scheduler, set `LEADS_IMAGE` to that tag in the current shell, and run `docker compose up -d --no-build --no-deps app`. Leave the additive database schema in place and restrict writes from the old application. Restore the current application by clearing that image override and recreating the app. For a database rollback, restore a dated backup into a separate volume and verify record and outreach counts before switching over. A downgrade can discard new fields, agreements and ownership information.
