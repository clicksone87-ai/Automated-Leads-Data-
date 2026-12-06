"""Register Prefect deployments with their schedules, then serve them (blocks forever).

Runs as the ``worker`` container's command: ``python -m leads.deploy``.
Workspace jobs use the configured timezone and their persisted due dates.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import structlog
from prefect import serve
from prefect.schedules import Cron

from leads import monitoring
from leads.log import configure_logging
from leads.settings import Settings, config_dir, get_settings

log = structlog.get_logger(__name__)


def build_deployments(settings: Settings) -> list[Any]:
    from leads.jobs import daily_preparation, workspace_statistics, workspace_tick

    return [
        workspace_tick.to_deployment(
            name="workspace",
            schedule=Cron("* * * * *", timezone=settings.timezone),
            concurrency_limit=1,
            description="Dispatch enabled Clicksone workspace operations",
        ),
        workspace_statistics.to_deployment(
            name="snapshot",
            schedule=Cron("0 1 * * *", timezone=settings.timezone),
            concurrency_limit=1,
        ),
        daily_preparation.to_deployment(
            name="morning-drafts",
            schedule=Cron("0 3,6,9,12,15,18,21 * * *", timezone="Asia/Karachi"),
            concurrency_limit=1,
        ),
    ]


def migrate() -> None:
    """Bring the schema up to date, so a new server needs no manual migration step."""
    # A separate process: alembic's env.py reconfigures logging, which would silence ours.
    ini = config_dir().parent / "alembic.ini"
    subprocess.run([sys.executable, "-m", "alembic", "-c", str(ini), "upgrade", "head"], check=True)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    monitoring.start(settings, "worker")
    migrate()
    serve(*build_deployments(settings))


if __name__ == "__main__":
    main()
