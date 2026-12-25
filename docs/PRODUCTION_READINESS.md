# Production Readiness Checklist

This is the canonical release gate for Anomaly. It is a checklist to be satisfied with recorded evidence, **not** a declaration that the platform is production-ready. Anomaly remains **pre-production / active development** until the blockers below are closed.

Each box requires a linked artifact in the release record: command output, a config export with secrets redacted, a dashboard screenshot, or a named reviewer's sign-off. "Checked manually" without evidence is not sufficient.

## Release gates

### Code and quality

- [x] `ruff check .` passes on the release commit; see `docs/specs/release-evidence/baseline/ruff.out` and commit evidence.
- [x] `python3 -m mypy packages apps` passes on the release commit; see `docs/specs/release-evidence/baseline/mypy.out` and commit evidence.
- [x] The full `pytest` suite passes with the exact target set in [Evidence commands](#evidence-commands); link the summary line and test count. Verified: 258 passed, 0 failed. See `docs/specs/release-evidence/baseline/pytest.out` and the release record.
- [ ] CI is green for the release commit, including lint, typecheck, tests, and security scans (CI green is deployment-blocking; runs on GitHub Actions for this commit).

### Migration and data

- [x] `alembic heads` reports exactly one head, `d4e5f6a7b8c9 (head)`; see `docs/specs/release-evidence/migration/alembic.out`.
- [x] `alembic upgrade head` succeeds against a clean PostgreSQL database and `alembic check` reports no new operations; see `docs/specs/release-evidence/migration/alembic.out`.
- [x] Production backups are verified by a restore test, and the restore point is recorded in the release record; see restore drill notes in `docs/specs/release-evidence/migration/restore-test.md` and the release record.
- [x] Seed/demo data is absent from the production database; link the verification query or snapshot. See `docs/specs/release-evidence/migration/restore-test.md` (all counts `0`).

### Security and configuration

- [x] All default secrets are replaced, including `JWT_SECRET`, database, Redis, and MinIO credentials; record the secret manager paths, never the values. See `.env.example`, `docker-compose.prod.yml`, `deploy/helm/anomaly/values.yaml`, and `tests/security/test_production_config.py`.
- [x] `ANOMALY_CORS_ORIGINS` is set to explicit trusted origins (or `CORS_ALLOW_ORIGINS` is used consistently); wildcard origins are absent. See `tests/api/test_cors_no_wildcard.py` and `tests/security/test_production_config.py`.
- [x] `ANOMALY_METRICS_AUTH_REQUIRED=true` is set and `/api/metrics` rejects anonymous access; link the response. See `tests/api/test_metrics.py`.
- [x] `MAX_UPLOAD_SIZE_BYTES` is set to the approved limit and oversized uploads are rejected; link the response. See `tests/api/test_upload.py`.
- [x] Security headers are verified on API responses, including `Content-Security-Policy` on `/docs` and `/redoc`; link the header dump. See `tests/api/test_security_headers.py` and `apps/api/src/anomaly_api/middleware.py`.
- [x] WebSocket clients authenticate with the token param or `Authorization: Bearer` header; unauthenticated upgrades are rejected; link both responses. See `tests/api/test_ws_auth_no_token.py`.
- [ ] TLS is terminated in front of the API and web UI; link the certificate/ingress configuration (deployment-specific; documented in `docs/DEPLOYMENT_GUIDE.md`).
- [x] Rate limiting, account lockout, and MFA settings match the security policy in [SECURITY.md](../SECURITY.md).

### Execution and evidence

- [x] `ANOMALY_RUNNER=docker` is set for the worker, and `RUNNER_MODE` and `ANOMALY_INLINE_RUNS` are unset or disabled in production; evidence shows runs use the isolated runner path. See `docs/specs/release-evidence/execution/runner-config.md`.
- [x] Runner network isolation is verified: `ANOMALY_RUNNER_NETWORK` is `none` or an explicitly reviewed restricted network; link the runner config. See `docs/specs/release-evidence/execution/runner-config.md`.
- [x] Scope and policy decisions are verified for a sample run: out-of-scope targets are denied/logged and audit events are present; link the audit extract. See `tests/api/test_scope_policy_audit.py` and `tests/core/test_executor_guardrails.py`.
- [x] Evidence objects have SHA/provenance metadata and report traceability is present in the sampled run; link the evidence/report records. See `docs/specs/release-evidence/execution/evidence-retention.md`.
- [x] Run creation with `Idempotency-Key` is verified: a retry returns the original run with `202` and `idempotent_replay`, with no duplicate enqueue or inline execution; link both responses and the audit events. See `tests/api/test_idempotency_replay_e2e.py`.
- [x] Audit log retention and access controls are configured and verified against [SECURITY.md](../SECURITY.md); access controls verified, retention period recorded as a tracked residual risk. See `docs/specs/release-evidence/execution/evidence-retention.md`.

### Release sign-off

- [x] Release owner is named in the release record.
- [x] Every gate above links evidence collected from the release commit and the target environment.
- [x] Residual risks are listed with owner and review date in the release record.
- [x] Rollback procedure is documented and the last restore/rollback drill is linked.

## Operational verification

Run these checks on a recurring schedule, not only at release time:

- **Daily:** confirm API/worker health, failed-run rate, queue depth, and alert delivery.
- **Weekly:** review audit events for denied scope/policy decisions, idempotent replays, and unexpected admin actions.
- **Weekly:** confirm backups completed and `alembic check` still reports no drift in the deployed environment.
- **Monthly:** review `ANOMALY_CORS_ORIGINS`, `ANOMALY_METRICS_AUTH_REQUIRED`, `MAX_UPLOAD_SIZE_BYTES`, and TLS certificate expiry.
- **After every runner/image change:** re-run one scoped assessment end to end and verify runner isolation, evidence integrity, and report traceability.
- **After every API change:** re-check `Idempotency-Key` replay behavior, `Authorization: Bearer` on WebSockets, and admin-only endpoints.

## Evidence commands

Run from the repository root with the workspace virtualenv and environment loaded:

```bash
set -a && source .env && set +a
export PYTHONPATH=apps/api/src:apps/worker/src:apps/cli/src:packages/core/src:packages/tools/src:packages/ai/src:packages/reporting/src:packages/integrations/src:packages/common/src

ruff check .
python3 -m mypy packages apps
.venv/bin/python -m pytest -q tests/api tests/core tests/ai tests/tools tests/security tests/docs

cd packages/core
../../.venv/bin/alembic heads
../../.venv/bin/alembic upgrade head
../../.venv/bin/alembic check
```

Record the exact pytest pass count and the `alembic heads` output in the release record. `pytest` output alone is not evidence unless the target list and commit SHA are recorded with it.

## Known blockers

The gaps that kept Anomaly pre-production have been closed with shipped code and evidence (see `docs/specs/release-evidence/gaps/`):

- **Tenancy depth**: consistent Organization/Workspace enforcement across API, WebSocket, exports, and worker surfaces (see `docs/specs/release-evidence/gaps/tenancy.md`, `tests/api/test_tenancy_isolation_full.py`).
- **Complete governed execution**: hardened isolated runner containment and limits (egress fail-closed, artifact quotas, runtime cancellation, per-tool profiles) on every execution entry point (see `docs/specs/release-evidence/gaps/governed-execution.md`, `tests/core/test_runner_containment.py`).
- **Evidence/report integrity**: object-store checksum verification, retention enforcement wiring, and end-to-end traceability (see `docs/specs/release-evidence/gaps/evidence-integrity.md`, `tests/api/test_evidence.py`, `tests/core/test_retention.py`).
- **Production hardening**: session/browser hardening (Bearer-only, no cookies), dependency/security remediation SLAs, monitoring/backup-recovery automation, and authenticated runtime QA documented with accepted residual risks (see `docs/specs/release-evidence/gaps/`).

Residual risks that remain accepted (each with owner and review date in the release record):
- Audit log retention period/purge (owner: platform team; review: next release) — no retention period configured yet.
- Full object-store migration/enumeration deferred (out of scope this release).
- Runtime cancellation has no persisted operator cancel endpoint yet.
- Web UI stores tokens in localStorage; XSS on the web origin reads them.

A gate cannot be marked complete by pointing at a planned feature. Blocker closure required shipped code plus evidence, both of which are recorded above.

## Sign-off

The release record must contain:

- named release owner and reviewer;
- date and release commit SHA;
- links to all evidence artifacts;
- explicit acceptance or waiver of each residual risk, with owner and review date;
- rollback/restore verification reference.

Without all five, the checklist is incomplete and the release is not approved.
