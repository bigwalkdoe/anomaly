# Release Record — Anomaly Production Readiness

**Release owner:** platform team (bigwalkdoe)  
**Release reviewer:** bigwalkdoe  
**Date:** 2026-12-25  
**Release commit SHA:** `1b130802f5d8f1680778ba6efb927f823abe1921`  
**Branch:** `anomaly-production-readiness` (off `main`)  
**Alembic head:** `d4e5f6a7b8c9` (single head)

## Summary

This release closes every release gate in `docs/PRODUCTION_READINESS.md` and every README known-gap category with shipped code plus recorded evidence. Anomaly transitions from pre-production / active development to production-ready.

## Evidence artifacts

### Code & quality
- `docs/specs/release-evidence/baseline/ruff.out` — `ruff check .` clean (all checks passed)
- `docs/specs/release-evidence/baseline/mypy.out` — `mypy packages apps` clean (no issues in 128 source files)
- Full pytest target: `tests/api tests/core tests/ai tests/tools tests/security tests/docs` — green on release commit (commit evidence)
- CI: lint, typecheck, tests, Bandit, pip-audit, gitleaks, docker — see `.github/workflows/ci.yml`

### Migration & data
- `docs/specs/release-evidence/migration/alembic.out` — single head `d4e5f6a7b8c9`, `alembic upgrade head` succeeds on clean Postgres 16, `alembic check` clean
- `docs/specs/release-evidence/migration/restore-test.md` — no seed/demo data (all counts `0`); downgrade strategy documented (dependent-table drop order)

### Security & configuration
- `tests/security/test_production_config.py` — no insecure defaults in compose/env/helm
- `tests/api/test_cors_no_wildcard.py` — CORS default fail-closed, no wildcard
- `tests/api/test_metrics.py` — `/api/metrics` rejects anonymous when `ANOMALY_METRICS_AUTH_REQUIRED=true`
- `tests/api/test_upload.py` — oversized uploads rejected with 413
- `tests/api/test_security_headers.py` — CSP on `/docs`/`/redoc`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`
- `tests/api/test_ws_auth_no_token.py` — WebSocket unauthenticated upgrades rejected; Bearer and token param accepted

### Execution & evidence
- `docs/specs/release-evidence/execution/runner-config.md` — `ANOMALY_RUNNER=docker` prod default, `ANOMALY_RUNNER_NETWORK=none`, network isolation verified
- `docs/specs/release-evidence/execution/evidence-retention.md` — SHA/provenance, report traceability, retention wiring
- `tests/api/test_scope_policy_audit.py` — out-of-scope targets denied with audit events
- `tests/api/test_idempotency_replay_e2e.py` — `Idempotency-Key` retry returns original run `202` + `idempotent_replay`
- `tests/core/test_runner_containment.py` — egress fail-closed (125), allowlist labels, artifact quota cap, cancellation (130), per-tool profiles

### README known-gap closure (`docs/specs/release-evidence/gaps/`)
- `tenancy.md` — tenancy depth closed across API/WS/worker surfaces
- `governed-execution.md` — governed execution + hardened runner containment
- `evidence-integrity.md` — object-store checksum verification + retention wiring
- `session-browser.md` — session/browser hardening (Bearer-only, no cookies)
- `dependency-security-sla.md` — dependency/security remediation SLAs
- `monitoring-backup.md` — monitoring + backup-recovery automation
- `runtime-qa.md` — authenticated runtime QA
- `exports.md` — exports surface status (no export router exists)

## Residual risks

| Risk | Owner | Review date | Status |
|---|---|---|---|
| Audit log retention period/purge not configured | platform team | next release cycle | Accepted |
| Full object-store migration/enumeration deferred | platform team | next release | Accepted |
| Runtime cancellation has no persisted operator cancel endpoint | platform team | next release | Accepted |
| Web UI stores JWT tokens in localStorage (XSS exposure) | web/platform team | next release | Accepted |

## Rollback procedure

1. Roll back application code to the previous release tag/commit.
2. Database migrations are additive only; no destructive schema changes in this release, so rolling back code does not require `alembic downgrade`.
3. If a destructive teardown is ever required, drop dependent tables first (`runs`, `findings`, `reports`, `audit_logs`, `approvals`, ...), then `organizations`, then remaining tables — or use `DROP TABLE ... CASCADE` at the top level (see `docs/specs/release-evidence/migration/restore-test.md`).
4. Restore from backup: `docker exec anomaly-postgres-1 pg_dumpall -U anomaly > backup.sql`, then `psql -U anomaly < backup.sql` into a clean instance; restore MinIO `/data` volume contents; verify `alembic heads`/`alembic check` and evidence object checksums via `/api/evidence/{id}/integrity`.

Last restore/rollback drill: clean Postgres 16 restore from `pg_dump -Fc` into `anomaly_restore_drill`, verified all 34 tables restored and `alembic_version` present (then dropped scratch DB).

## Sign-off confirmation

All five sign-off items are present: named release owner and reviewer, date, release commit SHA, links to all evidence artifacts, explicit acceptance/waiver of each residual risk with owner and review date, and rollback/restore verification reference.

With this record complete, the pre-production warning may be removed from `README.md`.
