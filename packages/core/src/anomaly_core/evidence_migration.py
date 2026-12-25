from __future__ import annotations

import hashlib
import os
from io import BytesIO
from uuid import uuid4

from minio import Minio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from anomaly_core.models import Evidence


def get_minio_client() -> Minio:
    return Minio(
        os.environ.get("MINIO_ENDPOINT", "localhost:9000"),
        access_key=os.environ.get("MINIO_ACCESS_KEY", "minioadmin"),
        secret_key=os.environ.get("MINIO_SECRET_KEY", "minioadmin"),
        secure=False,
    )


def _is_inline(evidence: Evidence) -> bool:
    meta = evidence.metadata or {}
    if meta.get("bucket") and meta.get("object_name"):
        return False
    return meta.get("storage_backend") != "minio"


async def migrate_inline_evidence(db: AsyncSession, *, dry_run: bool = False) -> dict[str, int]:
    """Migrate inline evidence records into MinIO object storage.

    Idempotent: evidence already carrying bucket/object_name metadata is skipped.
    Inline stdout/stderr content is preserved in metadata (marked migrated) until
    verification succeeds; nothing is deleted here.
    """
    bucket_name = os.environ.get("MINIO_BUCKET", "anomaly-evidence")
    client = get_minio_client()

    # Ensure bucket exists
    if not client.bucket_exists(bucket_name):
        client.make_bucket(bucket_name)

    rows = (await db.scalars(select(Evidence))).all()
    migrated = 0
    skipped = 0
    failed = 0
    for ev in rows:
        if not _is_inline(ev):
            skipped += 1
            continue
        meta = dict(ev.metadata or {})
        content = f"{meta.get('stdout', '')}\n{meta.get('stderr', '')}".encode(
            "utf-8", errors="replace"
        )
        sha256 = hashlib.sha256(content).hexdigest()
        object_name = f"migrated/{uuid4()}/evidence-{ev.id}.txt"
        if dry_run:
            migrated += 1
            continue
        try:
            client.put_object(
                bucket_name,
                object_name,
                BytesIO(content),
                len(content),
                content_type="text/plain; charset=utf-8",
            )
        except Exception:
            failed += 1
            continue
        meta.update(
            {
                "bucket": bucket_name,
                "object_name": object_name,
                "storage_backend": "minio",
                "sha256": sha256,
                "migrated_from_inline": True,
            }
        )
        ev.storage_key = f"{bucket_name}/{object_name}"
        ev.sha256 = sha256
        ev.metadata = meta
        migrated += 1
    if migrated > 0 and not dry_run:
        await db.commit()
    return {"migrated": migrated, "skipped": skipped, "failed": failed}
