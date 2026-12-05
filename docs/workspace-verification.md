# Clicksone workspace verification

## Final corrections on main

Application commit `7ec23b5` includes the previous feature branch and the corrections below. Verification was performed on 6 December 2026, Karachi time.

| Check | Result |
|---|---|
| Navigation | Twelve sections on desktop and mobile. Overview, All Leads, No Website, Broken Websites, Outdated Websites, Working Websites, Email Drafts, Sent Emails, Phone Leads, WhatsApp Prepared, WhatsApp Contacted and Recycle Bin. |
| Data preservation | 5,627,929 original businesses and 482 historical outreach rows preserved. No live bulk cleanup or deletion of a business was performed. |
| Gmail and history | Google verified the primary identity. The original environment refresh token was expired or revoked. The existing private primary-slot credential worked. Mailbox reconciliation found 480 confirmed sends and zero pending business drafts. The ten unaddressed review samples are outside business counts. No email was sent during verification. |
| Remaining businesses | 4,385,455 at the verification snapshot. The 480 processed businesses were each counted once. The snapshot had zero records in Recycle Bin and zero eligible phone leads with documented channel permission. Existing website checks can change live queue totals. |
| Recycle Bin and queues | Delete controls were verified on live directory and sent rows and in business details. Isolated PostGIS tests covered confirmed deletion, restoration to the previous workflow state, 72-hour expiry, permanent removal of business details, source exclusions and preserved history. No expiry was applied to a legacy archive. |
| US availability | The country filter returned 50 US businesses on its first page. Tests verified export with a separately configured postal disclosure and refusal when the required disclosure is missing. |
| Performance | On a fresh browser context, Overview took 3.86 s, the directory 981 ms, business details 480 ms, Next 343 ms and the reviewed broken-website queue 201 ms. Returning to Overview took 928 ms. A selective text search took 4.45 s on first measurement and 337 ms on repeat. The overview API repeated in 282 ms. The laptop's database and OS caches were retained. First-use Overview and search still exceeded their targets. |
| QA and deployment | 421 tests passed with two dependency deprecation warnings. Ruff and Mypy passed. The live dashboard and dated worker use the tested release. Schema revision 0012 and the new reviewed-website index were verified. The mobile viewport measured 375 px and reported zero JavaScript errors. |

## Earlier upgrade audit

Verified on the laptop on 6 December 2026 in Karachi. The application commit is `2535cf9` on `feature/clicksone-workspace`. The pre-upgrade commit was `994d7c6`. The active checkout for Git and Docker Compose is `D:\Automated Lead Data\LeadSystem`. The sibling `lead-automation` checkout and dated transfer copy are historical.

## Database

| Measure | Records |
|---|---:|
| Businesses, before and after | 5,627,929 |
| Outreach rows, before and after | 482 |
| Suppression rows, before and after | 0 |
| Usable email and phone | 2,242,347 |
| Usable email only | 172,784 |
| Usable phone only | 1,973,055 |
| Neither usable contact | 1,239,743 |
| At least one usable contact | 4,388,186 |
| Active directory after status and sanctions filters | 4,385,948 |
| Excluded from active directory | 1,241,981 |
| At least one invalid or placeholder contact | 3,177 |
| Archived businesses | 0 |
| Possible duplicate extra rows | 18,661 |

These counts measure stored contact formats. Ownership, permission, deliverability and WhatsApp registration require separate evidence. The duplicate audit groups by country, normalized business name and email. No production cleanup, email generation, mailbox export or sending took place.

Alembic advanced from 0005 to 0009. PostgreSQL verified eight new indexes covering the active directory, country, website status, newest date, archives, email permission, WhatsApp permission and cross-field trigram search. Column statistics were refreshed after indexing. An isolated PostGIS database completed a fresh upgrade, downgrade to 0005 and second upgrade to 0009.

## Live performance

Before the change, the first directory response took 125.46 s and page two took 13.73 s. The overview API exceeded the 180 s measurement window. Loading its HTML shell alone took 0.47 s.

| API measurement after deployment | First observed | Repeat |
|---|---:|---:|
| Overview | 918 ms | 53 ms |
| Directory, 50 records | 1,641 ms | 98 ms |
| Business details | 1,826 ms | 27 ms |
| Country filter, GB | 506 ms | 101 ms |
| Text search | 9,348 ms | 104 ms |
| Forward pagination, pages 2–8 | 360–1,183 ms | 87–118 ms |

A fresh Edge context showed Overview 1,548 ms after DOMContentLoaded. Returning to the cached tab took 83 ms. The first directory navigation took 1,036 ms, Next took 406 ms and Previous took 380 ms. Business details took 2,525 ms in that pass. A second browser context opened the directory in 1,466 ms and showed details in 343, 155 and 88 ms on successive opens. Eight outreach and management tabs opened. Mobile Settings fit a 375 px viewport with zero JavaScript page errors. First-use search and detail times varied and exceeded their targets in some runs. The application and browser were restarted for verification. Database and operating-system caches were retained, so a fully disk-cold benchmark remains unmeasured.

## Functional and operating checks

- The dashboard uses cursor pagination and saved aggregate snapshots. It includes country and website queues, recommended services, daily activity, provenance, suppression and archive review. Known source identities are recorded to prevent re-import after deletion. The optional cleanup requires a preview and confirmation.
- The campaign contains fourteen service groups at an initial fixed USD 100 per agreed service. Generation supports operator-approved free Groq, Gemini and OpenRouter routes. Validation covers pricing, links, opt-out language, signature, unsupported claims and prohibited phrasing. The shipped campaign has the requested Clicksone website, Behance and Fiverr links and the two-line “Regards,” and “Clicksone Team” signature. Operators can edit the price, links and catalog in Settings. [Campaign defaults](../config/campaign.json)
- Five mailbox slots maintain separate limits, ownership and sync state. The primary slot has authorization configured. All five are disabled. Four still require addresses and authentication. Simulated integrations covered the five-slot workflow, Gmail and IMAP drafts, confirmed sends, replies and opt-outs. Live identity verification and provider behavior for additional accounts remain pending operator sign-in. A local proposal can be prepared independently of mailbox export. Opening WhatsApp and manually confirming contact are separate actions.
- Collection and business refresh use the last successful completion plus 45 configurable days. Country rotation persists, and daily goals are configurable. The workload view uses 24 six-hour days per month. The dispatcher has independent switches for collection, refresh, website checking, AI, drafts and the two mailbox sync operations.
- The isolated suite passed **415 tests** with two dependency deprecation warnings. Ruff passed, and Mypy found zero issues across 69 source files. The integration tests used a disposable PostGIS database and simulated services. No paid service was added.
- PostgreSQL, the dashboard, Prefect and the worker were running at verification. Prefect confirmed completed scheduled runs at 01:19 and 01:20 Karachi. The dashboard heartbeat updated. Four superseded deployments were paused. All seven optional operations remain off and workload goals start at zero. Both dated automation containers have a 7 December 00:00 Karachi deadline and a disabled restart policy. A short-deadline container test exercised shutdown. [Automation](http://localhost:3300/#automation) · [Prefect](http://localhost:4200)

The baseline image remains available for rollback. Mailbox setup, workload configuration and recovery instructions are in the project guides. [README](../README.md) · [Setup and recovery](server-setup.md)
