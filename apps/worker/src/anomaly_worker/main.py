from __future__ import annotations

import os

from arq import cron
from arq.connections import RedisSettings

from .tasks import (
    dispatch_schedules_task,
    execute_run_task,
    migrate_inline_evidence_task,
    purge_retention_task,
)

# Production default: runs execute through the isolated Docker runner. Override with
# ANOMALY_RUNNER=fake for local/dev. Inline runs (RUNNER_MODE=inline /
# ANOMALY_INLINE_RUNS) are not enabled for the production worker.
os.environ.setdefault("ANOMALY_RUNNER", "docker")


class WorkerSettings:
    functions = [execute_run_task, migrate_inline_evidence_task]
    cron_jobs = [
        cron(dispatch_schedules_task, minute=None, second=0),
        cron(purge_retention_task, hour=3, minute=0, second=0),
    ]
    redis_settings = RedisSettings()
    max_jobs = 10
