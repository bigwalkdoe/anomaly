from __future__ import annotations

from typing import Any
from uuid import UUID

from anomaly_core.db import SessionLocal
from anomaly_core.evidence_migration import migrate_inline_evidence
from anomaly_core.retention import purge_expired_records
from anomaly_core.scheduler import dispatch_due_schedules

from .executor import execute_run


async def execute_run_task(ctx: Any, run_id: str) -> Any:
    async with SessionLocal() as db:
        return await execute_run(db, UUID(run_id))


async def dispatch_schedules_task(ctx: Any) -> Any:
    async with SessionLocal() as db:
        return await dispatch_due_schedules(db)


async def purge_retention_task(ctx: Any) -> dict[str, int]:
    async with SessionLocal() as db:
        return await purge_expired_records(db)


async def migrate_inline_evidence_task(ctx: Any, *, dry_run: bool = False) -> dict[str, int]:
    async with SessionLocal() as db:
        return await migrate_inline_evidence(db, dry_run=dry_run)
