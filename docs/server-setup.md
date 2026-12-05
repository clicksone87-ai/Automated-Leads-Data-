# Setup and recovery

Use Docker Engine with Compose v2 and the amd64 PostGIS image. Keep the dashboard and Prefect ports bound to loopback. For a remote machine, use an SSH tunnel to access those ports. Keep the database, backups and source downloads on persistent storage with enough space for full-data indexes and imports.

## Installation

Use the repository's README startup sequence for the database, migrations and dashboard. Maintain the same Compose project name when upgrading an existing installation so it opens the same volume. Keep `.env`, `secrets/`, `data/` and `backups/` private. Allow the dashboard container user to write its data and secrets directories. The worker only needs read access to credentials.

On a large upgraded database, run the following statement once after applying the indexes. It gives PostgreSQL the distribution of the newly added columns before serving interactive queries.

```sql
ANALYZE leads (email_permission, whatsapp_permission, assessment_source, status, country_iso2, website_status);
```

## Connect a mailbox

1. In Email Accounts, save the address and display name in an unused slot, with the slot initially disabled. Select Google OAuth or TLS IMAP.
2. For Google, configure a desktop OAuth client using the existing private client file or private environment variables. Use Connect Google account in the dashboard on localhost. The callback verifies the account identity and writes the slot token in the private secrets directory. Slot one can use the original matching primary account credentials.
3. For a domain mailbox supporting TLS IMAP with an app password, create `secrets/imap-N.json` where N is the slot. Supply string fields `email`, `host`, `password`, `drafts` and `sent` with the actual folder names. The optional `inbox` defaults to INBOX. Use port 993. Restrict file access to the operator and containers. The provider must retain Message-ID through manual sending for positive matching.
4. Set the daily drafts, maximum pending draft inventory and operating budget for that account. Enable the slot. Each account keeps its own drafts and sync history. The service validates the provider mailbox on export. Its operating budget also considers messages outside the application. Configure budgets within the provider's actual allowance. [Google Workspace limits](https://support.google.com/a/answer/166852) · [Personal Gmail limits](https://support.google.com/mail/answer/22839)
5. Record the business's channel-specific permission and verify the jurisdiction in the business record. Editing contact identity clears its permission. US mailbox export is blocked while the minimal creative lacks the required postal disclosure. The operator reviews other local requirements and WhatsApp consent before approval. [FTC commercial email guidance](https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business) · [WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy)

## Backups and rollback

Keep a tested PostgreSQL backup and copies of your private configuration on protected storage. The optional backup service belongs to the `backup` Compose profile. Operator campaign overrides and mailbox credentials live outside PostgreSQL and require separate backups.

On the December 2026 laptop deployment the pre-upgrade app image was preserved as `lead-automation-worker:baseline-994d7c6`. For application rollback, stop the worker and scheduler, set `LEADS_IMAGE` to that tag in the current shell, and run `docker compose up -d --no-build --no-deps app`. Leave the additive database schema in place and restrict writes from the old application. Restore the current application by clearing that image override and recreating the app. For a database rollback, restore a dated backup into a separate volume and verify record and outreach counts before switching over. A downgrade can discard new fields, agreements and ownership information.
