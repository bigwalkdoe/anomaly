# Gap closure — evidence/report integrity

## Shipped in this release

- **Object-store checksum verification:** upload evidence metadata records
  `bucket`, `object_name`, and `storage_backend`; `GET /api/evidence/{id}/integrity`
  downloads the object, recomputes SHA-256, and reports
  `storage_verification: "object_store"` with `verification: "match" | "mismatch"`
  and `computed_sha256`. MinIO connections are closed/released in `finally`.
- **Retention enforcement wiring:** worker cron `purge_retention_task` runs daily at
  03:00 and calls `purge_expired_records` (controlled by `evidence_retention_days` and
  `report_retention_days`; disabled when `<= 0`).
- **Traceability:** evidence rows carry SHA-256, collector/tool/run/engagement/org
  provenance; reports compare stored content against `report.generate` audit SHA.

## Coverage

- `tests/api/test_evidence.py` (inline integrity, provenance, tamper detection,
  object-store match/mismatch)
- `tests/api/test_reports_traceability.py`
- `tests/core/test_retention.py`
- `docs/specs/release-evidence/execution/evidence-retention.md`

## Residual

Full object-store migration/enumeration (moving legacy inline evidence into object
storage, object lifecycle rules) remains out of scope per the design spec. Audit log
retention period/purge remains an accepted residual risk: owner platform team, review
next release.
