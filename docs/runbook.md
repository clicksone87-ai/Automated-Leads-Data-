# Operator runbook

## Check service health

The local /api/workspace endpoint includes a worker heartbeat updated each minute. Check the most recent completed workspace-tick in Prefect. The statistics deployment runs at 01:00 in the configured timezone. The local statistics endpoint supports an on-demand refresh. [Dashboard](http://localhost:3300) · [Prefect](http://localhost:4200)

Use `docker compose --profile automation ps` to inspect containers and `docker compose logs --tail 50 worker` to diagnose a delayed heartbeat. Review logs locally because connector errors can include private details. A healthy dispatcher may have zero work when operations are disabled, a goal is zero, no eligible lead exists or a provider is cooling down.

## Collection and outreach

Enable collection and existing-business refresh independently. Their next due dates use the last successful operation. A partial source failure is recorded. The remaining sources can still contribute records. Check collection results in Prefect or the local workspace endpoint. Review and approve contact channels separately. Daily goals, confirmed free providers and mailbox capacity govern automatic preparation.

A draft belongs to its creating account. Review it in that mailbox. After a failed provider acknowledgment, check for an existing draft before releasing any local reservation. The worker checks sent messages and replies through separately enabled switches. Follow-up drafting is disabled. Use the Phone Leads queue to prepare WhatsApp and explicitly record the manual contact outcome.

For dated sessions, use the Windows start-today script. For setup, rollback and authorized account connection, use the project guides. [README](../README.md) · [Setup and rollback](server-setup.md)

## Foursquare OS Places

The dataset is gated. Request access to `foursquare/fsq-os-places` on Hugging Face, create
a read token and put it in `.env` as `HF_TOKEN`. The
newest release is used unless `sources.foursquare.uri` points at other files. A release
whose columns changed fails with the missing column names. Restart the worker after
changing `.env`.

## Data locations

| Path | Contents |
|---|---|
| `data/raw/source=<name>/run=<run_id>/` | raw parquet per source and run |
| `data/exports/` | CSV exports |
| `data/sanctions/` | downloaded OFAC SDN.CSV / ADD.CSV |
| `data/registries/<name>/` | registry bulk files |
| Docker volume `pgdata` | PostgreSQL data |
| Docker volume `prefect-data` | Prefect server DB (flow run history) |
