# Execution & evidence gate — evidence SHA/provenance + audit retention

## Evidence SHA/provenance (already shipped)

`anomaly_worker/executor.py` computes a SHA-256 over captured stdout+stderr and stores it on the `Evidence` record:
```
sha = hashlib.sha256(log_bytes).hexdigest()
ev = Evidence(
    ...
    sha256=sha,
    collector="worker",
    tool=run.tool,
    tool_version=...,
    metadata={
        "sha256": sha,
        "artifact_count": ...,
        "artifacts_truncated": ...,
        "organization_id": str(org_id) if org_id else None,
        "engagement_id": str(run.engagement_id),
        "run_id": str(run.id),
        "collector": "worker",
        "tool": run.tool,
        ...
    },
)
```
Evidence rows carry `organization_id` for tenant scoping. Report traceability (`/api/reports`, `/api/evidence/{id}/integrity`, report content SHA + recorded audit SHA) is in place.

Verified by the existing evidence/report integrity coverage (see `tests/api/test_evidence.py`, `tests/reporting`) and the design spec note that SHA/provenance, provenance (org/engagement/run/finding/collector/tool/storage_key), tamper detection, and traceability are all in place.

## Object-store verification and retention wiring (Task 4)

- **Object-store checksum verification:** upload evidence records `bucket`, `object_name`, and `storage_backend` in metadata; `/api/evidence/{id}/integrity` fetches the object through the MinIO client, recomputes SHA-256, and returns `storage_verification: "object_store"` plus `verification: "match" | "mismatch"` and `computed_sha256`. Object handles are closed and connections released in a `finally` block; fetch failures degrade to `unavailable`.
- **Retention wiring:** `purge_expired_records` was already implemented behind `evidence_retention_days` / `report_retention_days` (disabled when `<= 0`). The worker now schedules `purge_retention_task` daily at 03:00 (`apps/worker/src/anomaly_worker/main.py`, `apps/worker/src/anomaly_worker/tasks.py`).

Verified by:
- `tests/api/test_evidence.py::test_evidence_integrity_verifies_object_store_checksum`
- `tests/api/test_evidence.py::test_evidence_integrity_detects_object_store_tampering`
- `tests/core/test_retention.py::test_worker_retention_task_is_wired_to_purge`

Full object-store migration/enumeration remains out of scope; see `docs/specs/release-evidence/gaps/evidence-integrity.md`.

## Audit log retention vs SECURITY.md (Step 3.8)

`SECURITY.md` Production Checklist item "[ ] Review audit log retention policy" remains **unchecked** — no retention period, purge, or immutable-window configuration is implemented in this release.

What is verified in this release:
- Audit log is append-only and immutable (no update/delete path on `AuditLog`; rows are only inserted).
- Every state-changing action is recorded (`AuditService.log` with actor, action, resource_type/resource_id, engagement/organization, metadata).
- Audit reads are org-scoped: admins see only their org-scoped logs plus their own null-org actor logs (prevents cross-tenant null-org audit leakage) — `apps/api/src/anomaly_api/routers/audit.py`, regression in `tests/api/test_tenancy_isolation.py`.
- Access controls: audit listing/filtering requires authentication; scope/organization consistency predicate applied.

Residual risk: retention period/purge is not yet configured. Owner: platform team; review date: next release cycle. Recorded as an open residual risk in `docs/specs/release-evidence/release-record.md` (Task 5).
