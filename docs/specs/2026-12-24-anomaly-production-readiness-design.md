# Anomaly Production Readiness Design

**Status:** Draft — pending human approval (hard gate: nothing is built until approved).  
**Date:** 2026-12-24  
**Author:** AI coding agent (OpenCode)

## Intent and why

Anomaly is explicitly **pre-production / active development** (README warning). The project defines its own release gate in `docs/PRODUCTION_READINESS.md`: every box unchecked, plus four known gap categories in README (`tenancy depth`, `complete governed execution`, `evidence/report integrity`, `production hardening`). Closing those gaps with shipped code + collected evidence is the only path that removes the pre-production label.

This design defines the work to satisfy every release gate and close every known gap, with evidence tied to specific artifacts.

## Goals, non-goals, anti-goals

**Goals:**
1. Every `PRODUCTION_READINESS.md` release gate checked with linked evidence from the release commit.
2. All four README known-gap categories closed with shipped code.
3. Pre-production warning removed from README once gates pass with evidence.
4. No regression: `ruff check .`, `mypy packages apps`, full `pytest` suite, `alembic heads/check` all green.

**Non-goals:**
- New product features (asset intelligence, incident workflows, billing, compliance mappings).
- Full object-store migration (retention/enumeration deferred per current `TASKS.md` notes).
- Staging/monitoring/backup-recovery automation beyond verifying restore capability.

**Anti-goals (failure even if technically works):**
- A "green CI" with unchecked release-gate boxes.
- Tenancy enforcement only on some API surfaces.
- Runner containment that works in tests but not the real Docker worker path.
- Evidence/integrity gates without verifiable restore testing.

## Constraints

- Python 3.12+ uv workspace (7 packages + 3 apps), FastAPI API, ARQ worker, DockerRunner, Next.js web UI, Typer CLI.
- Tests must run against real services (Postgres/Redis/MinIO) via docker-compose where DB-backed.
- Alembic single head `d4e5f6a7b8c9` must be preserved; migrations are additive.
- All defaults are insecure (`JWT_SECRET`, `POSTGRES_PASSWORD`, etc.) — must be replaced via env/secret manager, never hardcoded.
- Keep `ruff check .` and `mypy packages apps` clean on every commit.
- No user-facing changes to the public API contract beyond what production-readiness requires (e.g., new `Idempotency-Key` behavior is already shipped).

## Approaches considered

**A1 — Systematic gate closure (this design).** Close every `PRODUCTION_READINESS.md` box and README gap with code + evidence, in dependency order. Tradeoff: large surface, many commits; why picked: it's the only path that actually removes the pre-production label, and the project already defines what "done" means.

**A2 — Infra/runtime only.** Harden `docker-compose.prod.yml`, env secrets, TLS, health checks. Tradeoff: leaves code gaps (tenancy, runner containment) open; rejected because release gate requires code gates too.

**A3 — Code gaps only.** Close README categories without collecting release-gate evidence. Tradeoff: label stays; rejected for same reason.

**Selected:** A1. No sensible alternative produces the stated outcome.

## Parts of the how (as decided)

The work is ordered so each phase depends only on prior phases or untouched code. Each phase produces code + the evidence artifact(s) its gate requires.

### Phase 0 — Baseline verification (no code change)
Re-run the three quality gates on `main` and record outputs as the release baseline:
- `ruff check .`
- `python3 -m mypy packages apps`
- `python3 -m pytest -q tests/api tests/core tests/ai tests/tools tests/security tests/docs` (257 passed expected)
- `alembic heads` / `alembic check`

Evidence: command outputs saved to `docs/specs/release-evidence/baseline/` (committed by path).

### Phase 1 — Migration & data gate
- Verify `alembic heads` == `d4e5f6a7b8c9 (head)`; `alembic upgrade head` + `alembic check` on a clean Postgres 16 DB (docker).
- Verify no seed/demo data in production DB path (query snapshot).
- Document downgrade strategy for the unnamed-FK historical migration (remaining item in `TASKS.md`).

Evidence: `alembic` outputs + restore-test note to `docs/specs/release-evidence/migration/`.

### Phase 2 — Security & configuration gate
- Confirm `ANOMALY_CORS_ORIGINS` / `CORS_ALLOW_ORIGINS` consistent, no wildcard origins (audit `docker-compose.prod.yml`, `.env.example`, API middleware).
- Confirm `ANOMALY_METRICS_AUTH_REQUIRED=true` default/behavior and `/api/metrics` rejects anonymous when enabled (test + response dump).
- Confirm `MAX_UPLOAD_SIZE_BYTES` enforced + oversized upload rejected (test + response dump).
- Security headers verified on API responses incl. CSP on `/docs`/`/redoc` (header dump; already partly shipped in middleware).
- WS auth: token param + `Authorization: Bearer` both accepted; unauthenticated upgrades rejected (both responses).
- TLS termination documented for reverse proxy (ingress config example).
- Rate limiting / lockout / MFA vs `SECURITY.md` (audit + doc).

Evidence: config exports with secrets redacted + response dumps to `docs/specs/release-evidence/security/`.

### Phase 3 — Execution & evidence gate
- Confirm `ANOMALY_RUNNER=docker` set for worker; `RUNNER_MODE`/`ANOMALY_INLINE_RUNS` unset/disabled in prod (env audit).
- Verify runner network isolation: `ANOMALY_RUNNER_NETWORK=none` or reviewed restricted network (runner config dump).
- Scope/policy sample run: out-of-scope targets denied/logged + audit events (audit extract; executor guardrails already exist).
- Evidence objects SHA/provenance + report traceability sampled run (evidence/report records; already partly shipped).
- `Idempotency-Key` retry returns original run `202` + `idempotent_replay`, no duplicate enqueue/inline execution (both responses + audit events; already shipped).
- Audit log retention + access controls vs `SECURITY.md` (audit).

Evidence: runner config + audit extracts + replay responses to `docs/specs/release-evidence/execution/`.

### Phase 4 — Close remaining README known gaps
1. **Tenancy depth:** server-side org/tenant enforcement across every API, WebSocket, export, worker surface (audit surfaces; fix leaks where found).
2. **Complete governed execution:** approvals/policy/manifest/enqueue on every execution entry point; hardened isolated runner containment/limits in the real Docker path (egress allow-list, artifact quotas, runtime cancellation, per-tool profiles).
3. **Evidence/report integrity:** object-store checksum verification, retention enforcement wiring, end-to-end traceability (restore-capable; full object-store migration deferred).
4. **Production hardening:** session/browser hardening, dependency/security remediation SLAs, staging/monitoring/backup-recovery automation, authenticated runtime QA.

Evidence: per-gap code + test coverage + operation notes to `docs/specs/release-evidence/gaps/`.

### Phase 5 — Release sign-off artifacts
- Named release owner + reviewer.
- Release commit SHA + date.
- Links to all evidence artifacts.
- Residual risks with owner + review date, each accepted/waived.
- Rollback procedure + last restore/rollback drill reference.

Evidence: `docs/specs/release-evidence/release-record.md` + README pre-production warning removed.

## What's left to the builder

After approval, the builder (me) will:
1. Implement each phase's code changes following existing patterns (FastAPI deps, shared policy/enqueue flow, DockerRunner, Alembic additive migrations).
2. Add/extend tests per phase; run `ruff check .`, `mypy packages apps`, targeted pytest, full pytest before each commit.
3. Collect evidence outputs into `docs/specs/release-evidence/<phase>/` and commit by path.
4. Update `docs/PRODUCTION_READINESS.md` checkboxes as gates pass, and remove the README pre-production warning at the end.
5. Do **not** build anything until this doc is approved.

## Approval requested

Please review this design. If it looks right, say so and I'll commit it (by path) and move to the plan via `writing-plans`. If anything should change in scope or order, say what and I'll revise.
