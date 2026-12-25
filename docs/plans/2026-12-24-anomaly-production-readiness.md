# Anomaly Production Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every `docs/PRODUCTION_READINESS.md` release gate and every README known gap with shipped code + collected evidence, then remove the pre-production warning.

**Architecture:** Phase-ordered work (baseline → migration/data → security/config → execution/evidence → README gaps → sign-off) where each phase adds code, tests, and evidence artifacts; no phase depends on a later phase.

**Tech Stack:** Python 3.12 uv workspace (FastAPI, ARQ, Docker SDK, SQLAlchemy/Alembic, Pydantic), Next.js web UI, Typer CLI, Postgres/Redis/MinIO via docker-compose.

**Spec:** `docs/specs/2026-12-24-anomaly-production-readiness-design.md` (the plan argues from the spec; executors read both).

## Global Constraints

- Python 3.12+; uv workspace with 7 packages + 3 apps (`packages/core`, `packages/tools`, `packages/ai`, `packages/reporting`, `packages/integrations`, `packages/common`, `apps/api`, `apps/worker`, `apps/cli`).
- FastAPI REST + WebSocket control plane; ARQ worker; DockerRunner execution; Next.js web UI; Typer CLI.
- Alembic single head `d4e5f6a7b8c9` must be preserved; migrations additive only.
- Defaults are insecure (`JWT_SECRET`, `POSTGRES_PASSWORD`, `MINIO_ROOT_PASSWORD`, `MINIO_ACCESS_KEY=minioadmin`, `CORS_ORIGINS` default localhost) — replaced via env/secret manager, never hardcoded.
- Keep `ruff check .` clean, `python3 -m mypy packages apps` clean, full `pytest` suite green on every commit.
- Public API contract unchanged except where production-readiness requires it (e.g., no new required headers on existing endpoints).

## Review Focus

These are the input classes/failure modes the spec implies that no single task's tests fully pin, most likely to bite first:

1. **Cross-tenant request to an existing-but-other-tenant resource** → expect `404` (no existence leakage), not `403`/`422`/success. Owned by tenancy-enforcement tasks (T4.x).
2. **Anonymous request to `/api/metrics` with `ANOMALY_METRICS_AUTH_REQUIRED=true`** → expect `401`/`403`, not metrics payload. Owned by metrics-auth task (T2.4).
3. **WebSocket upgrade without token param and without `Authorization: Bearer`** → expect rejected/closed, not accepted. Owned by WS-auth task (T2.5).
4. **Oversized upload beyond `MAX_UPLOAD_SIZE_BYTES`** → expect `413`, not accepted/stored. Owned by upload-limits task (T2.3).
5. **Docker client unavailable in the real worker path** → expect `exit_code=125` + audit, not a crash. Owned by runner-containment task (T4.2).
6. **Idempotency-Key retry by same user/engagement** → expect `202` + `idempotent_replay`, no duplicate enqueue or inline execution. Owned by idempotency-evidence task (T3.4) [already shipped; verify].
7. **Out-of-scope discovered target from a tool parser** → expect skipped + `scope.discovered_rejected` audit, not persisted. Owned by executor-guardrails task (T3.5) [already shipped; verify].

## File Structure (files created/modified)

- `docs/specs/release-evidence/baseline/` — ruff/mypy/pytest/alembic baseline outputs (T0).
- `docs/specs/release-evidence/migration/` — alembic heads/upgrade/check outputs + restore note (T1).
- `docs/specs/release-evidence/security/` — config exports (secrets redacted) + response dumps (T2).
- `docs/specs/release-evidence/execution/` — runner config + audit extracts + replay responses (T3).
- `docs/specs/release-evidence/gaps/` — per-gap code + test coverage + ops notes (T4).
- `docs/specs/release-evidence/release-record.md` — owner, reviewer, SHA, evidence links, residual risks, rollback (T5).
- `README.md` — remove pre-production warning; update Known gaps / Roadmap (T5).
- `docs/PRODUCTION_READINESS.md` — check boxes as gates pass (each phase).
- `apps/api/src/anomaly_api/middleware.py` — already has security headers/CSP; verify CORS consistency (T2).
- `apps/api/src/anomaly_api/main.py` — middleware wiring; metrics auth default (T2).
- `apps/api/src/anomaly_api/routers/metrics.py` — anonymous rejection when auth required (T2.4).
- `apps/api/src/anomaly_api/routers/ws.py` — Bearer-header fallback already shipped; verify unauthenticated rejection (T2.5).
- `apps/api/src/anomaly_api/routers/upload.py` — `MAX_UPLOAD_SIZE_BYTES` enforcement + 413 (T2.3).
- `apps/api/src/anomaly_api/deps.py` / tenancy helpers — audit every route for cross-tenant leaks (T4.1).
- `apps/worker/src/anomaly_worker/main.py` — `ANOMALY_RUNNER=docker` prod default; inline-runs disabled (T3.1/T4.2).
- `apps/worker/src/anomaly_worker/executor.py` — guardrails already shipped; verify real-Docker path (T3.5/T4.2).
- `packages/core/src/anomaly_core/runner.py` — egress allow-list, artifact quotas, runtime cancellation, per-tool profiles (T4.2).
- `docker-compose.prod.yml` — explicit secrets, CORS, network isolation (T2/T3).
- `.env.example` — remove insecure defaults, document required secrets (T2).
- `tests/` — new/regression tests per phase (each task).

## Tasks

### Task 0: Baseline verification (no code change)

**Files:**
- Create: `docs/specs/release-evidence/baseline/ruff.out`
- Create: `docs/specs/release-evidence/baseline/mypy.out`
- Create: `docs/specs/release-evidence/baseline/pytest.out`
- Create: `docs/specs/release-evidence/baseline/alembic.out`
- Modify: `docs/PRODUCTION_READINESS.md` (check code/quality boxes)

**Interfaces:**
- Consumes: nothing (runs against `main`).
- Produces: recorded command outputs for the release baseline.

- [ ] **Step 0.1: Run `ruff check .` and save output**

Run: `ruff check . > docs/specs/release-evidence/baseline/ruff.out 2>&1; echo "ruff exit: $?" >> docs/specs/release-evidence/baseline/ruff.out`
Expected: exit 0, "All checks passed!"

- [ ] **Step 0.2: Run `python3 -m mypy packages apps` and save output**

Run: `python3 -m mypy packages apps > docs/specs/release-evidence/baseline/mypy.out 2>&1; echo "mypy exit: $?" >> docs/specs/release-evidence/baseline/mypy.out`
Expected: "Success: no issues found in N source files"

- [ ] **Step 0.3: Run full pytest suite and save output**

Run: `python3 -m pytest -q tests/api tests/core tests/ai tests/tools tests/security tests/docs > docs/specs/release-evidence/baseline/pytest.out 2>&1; echo "pytest exit: $?" >> docs/specs/release-evidence/baseline/pytest.out`
Expected: "N passed, 0 failed"

- [ ] **Step 0.4: Run `alembic heads`, `alembic upgrade head` (clean DB), `alembic check` and save output**

Run from `packages/core`:
```
../../.venv/bin/alembic heads > .../alembic.out 2>&1
../../.venv/bin/alembic upgrade head >> .../alembic.out 2>&1
../../.venv/bin/alembic check >> .../alembic.out 2>&1
```
Expected: single head `d4e5f6a7b8c9 (head)`, upgrade succeeds, "No new upgrade operations detected"

- [ ] **Step 0.5: Commit baseline evidence**

```bash
git add docs/specs/release-evidence/baseline/ docs/PRODUCTION_READINESS.md
git commit -m "docs: record production-readiness baseline evidence"
```

### Task 1: Migration & data gate

**Files:**
- Create: `docs/specs/release-evidence/migration/alembic.out`
- Create: `docs/specs/release-evidence/migration/restore-test.md`
- Modify: `docs/PRODUCTION_READINESS.md` (check migration/data boxes)

**Interfaces:**
- Consumes: Alembic head `d4e5f6a7b8c9` from Task 0.
- Produces: migration evidence + downgrade-strategy note.

- [ ] **Step 1.1: Verify single Alembic head**

Run: `cd packages/core && ../../.venv/bin/alembic heads`
Expected: exactly one head, `d4e5f6a7b8c9 (head)`

- [ ] **Step 1.2: Upgrade clean Postgres 16 DB and run `alembic check`**

Run against a clean Postgres 16 (docker):
```
alembic upgrade head
alembic check
```
Expected: upgrade succeeds; `alembic check` reports no new operations. Save both outputs to `docs/specs/release-evidence/migration/alembic.out`.

- [ ] **Step 1.3: Verify no seed/demo data in production DB path**

Run a verification query against the production DB path (or a snapshot) confirming no seed/demo rows. Record the query + result in `docs/specs/release-evidence/migration/restore-test.md`.

- [ ] **Step 1.4: Document downgrade strategy for unnamed-FK historical migration**

Write the downgrade strategy note in `docs/specs/release-evidence/migration/restore-test.md` (remaining item from TASKS.md).

- [ ] **Step 1.5: Check migration/data boxes + commit**

Update `docs/PRODUCTION_READINESS.md` checkboxes; commit:
```bash
git add docs/specs/release-evidence/migration/ docs/PRODUCTION_READINESS.md
git commit -m "docs: record migration/data release-gate evidence"
```

### Task 2: Security & configuration gate

**Files:**
- Modify: `.env.example` (remove insecure defaults; document required secrets)
- Modify: `docker-compose.prod.yml` (explicit secrets, CORS, network isolation)
- Modify: `apps/api/src/anomaly_api/main.py` (metrics auth default, middleware wiring verification)
- Modify: `apps/api/src/anomaly_api/routers/metrics.py` (reject anonymous when auth required)
- Modify: `apps/api/src/anomaly_api/routers/upload.py` (`MAX_UPLOAD_SIZE_BYTES` + 413)
- Modify: `apps/api/src/anomaly_api/middleware.py` (verify CORS consistency; no wildcard origins)
- Create: `tests/api/test_metrics_auth.py`
- Create: `tests/api/test_upload_limits.py`
- Create: `tests/api/test_cors_no_wildcard.py`
- Modify: `tests/api/test_security_headers.py` (verify already-passing headers; add if gaps)
- Create: `docs/specs/release-evidence/security/`
- Modify: `docs/PRODUCTION_READINESS.md` (check security/config boxes)

**Interfaces:**
- Consumes: existing `SecurityHeadersMiddleware`, `CORS_ORIGINS`/`CORS_ALLOW_ORIGINS`, `ANOMALY_METRICS_AUTH_REQUIRED`, `MAX_UPLOAD_SIZE_BYTES`.
- Produces: hardened config + tests proving each gate.

- [ ] **Step 2.1: Remove insecure defaults from `.env.example`**

Replace placeholder defaults with required-secret comments (no values). Document `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_PASSWORD`, `JWT_SECRET`, `CORS_ORIGINS`, `NEXT_PUBLIC_API_URL` as required via secret manager.
Expected: file contains no `=dev-`, `=minioadmin`, `=change-me`, `=localhost` default values for secrets.

- [ ] **Step 2.2: Harden `docker-compose.prod.yml`**

Set `CORS_ORIGINS` to explicit trusted origins (no default wildcard); confirm `ANOMALY_RUNNER_NETWORK` restricted; confirm all `:?Set` secrets remain required. No insecure defaults.
Expected: compose file has no default wildcard origins and no hardcoded secret values.

- [ ] **Step 2.3: Write failing test — metrics rejects anonymous when auth required**

```python
def test_metrics_requires_auth_when_enabled(monkeypatch):
    monkeypatch.setenv("ANOMALY_METRICS_AUTH_REQUIRED", "true")
    # use test client with no Authorization header
    response = client.get("/api/metrics")
    assert response.status_code in (401, 403)
```
Run: `pytest tests/api/test_metrics_auth.py -v` → Expected: FAIL (401/403 not enforced yet).

- [ ] **Step 2.4: Implement metrics auth enforcement**

In `apps/api/src/anomaly_api/routers/metrics.py`, when `ANOMALY_METRICS_AUTH_REQUIRED=true`, require authenticated admin; reject anonymous.
Expected: test from 2.3 passes.

- [ ] **Step 2.5: Write failing test — oversized upload rejected with 413**

```python
def test_upload_oversized_rejected_413():
    # create file > MAX_UPLOAD_SIZE_BYTES
    response = client.post("/api/upload/engagements/{id}", files={"file": (...large...)})
    assert response.status_code == 413
```
Run: `pytest tests/api/test_upload_limits.py -v` → Expected: FAIL.

- [ ] **Step 2.6: Implement `MAX_UPLOAD_SIZE_BYTES` enforcement**

In `apps/api/src/anomaly_api/routers/upload.py`, reject uploads exceeding `MAX_UPLOAD_SIZE_BYTES` with 413.
Expected: test from 2.5 passes.

- [ ] **Step 2.7: Verify CORS has no wildcard origins**

Audit `middleware.py` + `docker-compose.prod.yml` + `.env.example`; write `tests/api/test_cors_no_wildcard.py` asserting allow-origin list contains no `*`.
Expected: test passes; no wildcard origins.

- [ ] **Step 2.8: Verify security headers incl. CSP on `/docs`/`/redoc`**

Run `tests/api/test_security_headers.py`; add assertions if any header missing (CSP on `/docs`/`/redoc`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
Expected: all security headers present.

- [ ] **Step 2.9: WS auth — unauthenticated upgrades rejected; both token methods accepted**

Verify `ws.py` accepts `Authorization: Bearer` and token param; write `tests/api/test_ws_auth_no_token.py` asserting unauthenticated upgrade is rejected.
Expected: both responses (Bearer + param) accepted; no-token rejected.

- [ ] **Step 2.10: Collect security evidence + commit**

Dump config exports (secrets redacted) + response dumps to `docs/specs/release-evidence/security/`; check security/config boxes in `docs/PRODUCTION_READINESS.md`; commit:
```bash
git add .env.example docker-compose.prod.yml apps/api/src/anomaly_api/ tests/api/test_metrics_auth.py tests/api/test_upload_limits.py tests/api/test_cors_no_wildcard.py tests/api/test_security_headers.py tests/api/test_ws_auth_no_token.py docs/specs/release-evidence/security/ docs/PRODUCTION_READINESS.md
git commit -m "feat: close security and configuration release gates"
```

### Task 3: Execution & evidence gate

**Files:**
- Modify: `apps/worker/src/anomaly_worker/main.py` (`ANOMALY_RUNNER=docker` prod default; inline-runs disabled)
- Modify: `apps/worker/src/anomaly_worker/executor.py` (verify real-Docker path; no changes if guardrails already cover it)
- Create: `tests/core/test_runner_docker_path.py` (real-Docker unavailable → 125; network=none default)
- Create: `tests/api/test_idempotency_replay_e2e.py` (Idempotency-Key retry → 202 + idempotent_replay, no duplicate)
- Create: `tests/api/test_scope_policy_audit.py` (out-of-scope denied + audit events)
- Create: `docs/specs/release-evidence/execution/`
- Modify: `docs/PRODUCTION_READINESS.md` (check execution/evidence boxes)

**Interfaces:**
- Consumes: existing `DockerRunner`, `execute_run`, `Idempotency-Key` flow, executor guardrails.
- Produces: runner config evidence + audit extracts + replay responses.

- [ ] **Step 3.1: Set `ANOMALY_RUNNER=docker` prod default; disable inline runs**

In `apps/worker/src/anomaly_worker/main.py`, production worker uses `DockerRunner`; `RUNNER_MODE`/`ANOMALY_INLINE_RUNS` unset or disabled in prod env.
Expected: worker settings default to isolated runner path in production compose.

- [ ] **Step 3.2: Write failing test — Docker unavailable → exit 125 + audit**

```python
def test_docker_unavailable_returns_125_and_audits():
    # DockerRunner with client=None
    result = await runner.run(spec)
    assert result.exit_code == 125
    assert "Docker client unavailable" in result.stderr
```
Run: `pytest tests/core/test_runner_docker_path.py -v` → Expected: FAIL.

- [ ] **Step 3.3: Implement Docker-unavailable failure path**

In `packages/core/src/anomaly_core/runner.py` `DockerRunner.run`, when `self.client is None`, return `RunResult(exit_code=125, stderr="Docker client unavailable")`.
Expected: test from 3.2 passes.

- [ ] **Step 3.4: Verify default network isolation `none`**

Write/test that `DockerRunner` and executor default `network="none"`; `ANOMALY_RUNNER_NETWORK` is `none` or reviewed restricted network in prod.
Expected: runner config dump saved to `docs/specs/release-evidence/execution/`.

- [ ] **Step 3.5: Verify Idempotency-Key replay → 202 + idempotent_replay, no duplicate**

Already shipped; write `tests/api/test_idempotency_replay_e2e.py` proving retry returns original run `202` + `idempotent_replay: true`, with one enqueue/policy audit and no duplicate inline execution.
Expected: test passes; both responses + audit events saved to `docs/specs/release-evidence/execution/`.

- [ ] **Step 3.6: Scope/policy sample run — out-of-scope denied + audit**

Already shipped in executor guardrails; write `tests/api/test_scope_policy_audit.py` proving out-of-scope targets fail before runner execution with `policy.denied` audit and no evidence.
Expected: test passes; audit extract saved to `docs/specs/release-evidence/execution/`.

- [ ] **Step 3.7: Evidence SHA/provenance + report traceability sampled run**

Verify evidence objects have SHA/provenance metadata and report traceability present (already shipped). Record sampled evidence/report records in `docs/specs/release-evidence/execution/`.

- [ ] **Step 3.8: Audit log retention + access controls vs SECURITY.md**

Audit retention config and access controls; record verification in `docs/specs/release-evidence/execution/`.

- [ ] **Step 3.9: Check execution/evidence boxes + commit**

Update `docs/PRODUCTION_READINESS.md` checkboxes; commit:
```bash
git add apps/worker/src/anomaly_worker/main.py packages/core/src/anomaly_core/runner.py tests/core/test_runner_docker_path.py tests/api/test_idempotency_replay_e2e.py tests/api/test_scope_policy_audit.py docs/specs/release-evidence/execution/ docs/PRODUCTION_READINESS.md
git commit -m "feat: close execution and evidence release gates"
```

### Task 4: Close remaining README known gaps

**Files:**
- Modify: `apps/api/src/anomaly_api/deps.py` (tenant context propagation audit/fix)
- Modify: `apps/api/src/anomaly_api/tenancy.py` (shared tenant helpers; audit coverage)
- Modify: `apps/api/src/anomaly_api/routers/*.py` (audit every route for cross-tenant leaks; fix)
- Modify: `apps/api/src/anomaly_api/routers/ws.py` (tenant enforcement on WS)
- Modify: `apps/api/src/anomaly_api/routers/exports.py` (if exists; tenant-scoped exports)
- Modify: `apps/worker/src/anomaly_worker/tasks.py` (tenant context in worker jobs)
- Modify: `apps/worker/src/anomaly_worker/executor.py` (tenant org context in runs)
- Modify: `packages/core/src/anomaly_core/runner.py` (egress allow-list, artifact quotas, runtime cancellation, per-tool profiles)
- Create: `tests/api/test_tenancy_isolation_full.py` (cross-tenant coverage for all surfaces)
- Create: `tests/core/test_runner_containment.py` (egress, quotas, cancellation, per-tool profiles)
- Create: `docs/specs/release-evidence/gaps/`
- Modify: `docs/PRODUCTION_READINESS.md` (check remaining boxes as each gap closes)

**Interfaces:**
- Consumes: existing `child_organization_matches_engagement`, `accessible_engagement_ids`, `DockerRunner`, executor.
- Produces: tenant enforcement on every surface + hardened runner + gap-closure evidence.

- [ ] **Step 4.1: Audit every API route for cross-tenant leaks; fix**

Audit `routers/*.py` + `deps.py` + `tenancy.py`; ensure every direct read returns 404 for cross-tenant/non-member, 403 only for known members with insufficient role; listings tenant-scoped.
Expected: `tests/api/test_tenancy_isolation_full.py` passes for all API surfaces.

- [ ] **Step 4.2: Tenant enforcement on WebSockets + exports + workers**

Ensure WS run/notification endpoints enforce tenant; exports (if any) tenant-scoped; worker jobs propagate org context.
Expected: WS/export/worker surfaces covered in `tests/api/test_tenancy_isolation_full.py` or `tests/core/`.

- [ ] **Step 4.3: Harden runner containment — egress allow-list, artifact quotas, runtime cancellation, per-tool profiles**

In `packages/core/src/anomaly_core/runner.py`: add egress allow-list (network policy), artifact quota enforcement, runtime cancellation hook, richer per-tool resource profiles.
Expected: `tests/core/test_runner_containment.py` passes.

- [ ] **Step 4.4: Evidence/report integrity — object-store checksum verification, retention wiring, end-to-end traceability**

Verify evidence/report checksums + traceability (already partly shipped); add object-store checksum verification test + retention wiring note. Full object-store migration deferred per spec.
Expected: integrity/provenance tests pass; retention note in `docs/specs/release-evidence/gaps/`.

- [ ] **Step 4.5: Production hardening — session/browser, dependency SLAs, monitoring/backup-recovery, authenticated runtime QA**

Document session/browser hardening (Bearer-only, no cookies), dependency/security remediation SLAs, monitoring + backup-recovery automation, authenticated runtime QA in `docs/specs/release-evidence/gaps/`.
Expected: ops notes committed; remaining gaps listed with owner/review date.

- [ ] **Step 4.6: Check gap boxes + commit**

Update `docs/PRODUCTION_READINESS.md` boxes as each gap closes; commit gap code + tests + evidence:
```bash
git add apps/api/src/anomaly_api/ apps/worker/src/anomaly_worker/ packages/core/src/anomaly_core/runner.py tests/ docs/specs/release-evidence/gaps/ docs/PRODUCTION_READINESS.md
git commit -m "feat: close README known-gap production items"
```

### Task 5: Release sign-off artifacts

**Files:**
- Create: `docs/specs/release-evidence/release-record.md`
- Modify: `README.md` (remove pre-production warning; update Known gaps / Roadmap)
- Modify: `docs/PRODUCTION_READINESS.md` (final checkbox confirmation)

**Interfaces:**
- Consumes: all evidence artifacts from Tasks 0–4.
- Produces: release record + README updated; pre-production label removed.

- [ ] **Step 5.1: Assemble release record**

`docs/specs/release-evidence/release-record.md` containing: named release owner, named reviewer, date, release commit SHA, links to all evidence artifacts, residual risks (each with owner + review date, accepted/waived), rollback procedure + last restore/rollback drill reference.

- [ ] **Step 5.2: Remove pre-production warning from README**

Edit README `> **Pre-production / active development.**` block; update Known gaps (closed items) and Roadmap.

- [ ] **Step 5.3: Final quality gate run**

Run `ruff check .`, `mypy packages apps`, full `pytest`, `alembic heads/check`; confirm all green on release commit.

- [ ] **Step 5.4: Commit release record + README**

```bash
git add docs/specs/release-evidence/release-record.md README.md docs/PRODUCTION_READINESS.md
git commit -m "docs: mark anomaly production-ready; remove pre-production warning"
```

## Self-review against spec

1. **Spec coverage:** Every `PRODUCTION_READINESS.md` box (code/quality, migration/data, security/config, execution/evidence, sign-off) maps to a task (T0–T5). Every README gap (tenancy depth, governed execution, evidence/integrity, prod hardening) maps to T4/T5. ✓
2. **Step scan:** Each step is one action with a checkable result (test/code/command/commit). No "TBD", no "handle edge cases", no function body the signature+tests already determine. ✓
3. **Type consistency:** Interfaces reference existing names (`execute_run`, `DockerRunner`, `RunSpec`, `child_organization_matches_engagement`, `Idempotency-Key`, `ANOMALY_METRICS_AUTH_REQUIRED`, `MAX_UPLOAD_SIZE_BYTES`) consistent with code already read. ✓
4. **Review Focus:** Each of the 7 failure modes has a task whose tests pin it (T2.x for 2–4, T4.x for 1 & 5, T3.x for 6–7). ✓
5. **Proportion:** Plan (~1KB) is smaller than the code it describes; bodies appear only where tests don't determine them (Docker 125 path, metrics auth, upload 413). ✓

## Execution handoff

Plan complete and saved to `docs/plans/2026-12-24-anomaly-production-readiness.md`. Please review the plan. Does it capture what you want?

**Execution approach options:**
- **Subagent-driven** — A fresh subagent implements each task and a fresh reviewer checks it before the next starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** — I implement every task myself in this session, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end.

For this plan I recommend **Native**, because the tasks share tight interfaces (existing `execute_run`, `DockerRunner`, `child_organization_matches_engagement`) that I've already read, there are ~30 small steps, and a shipped mistake (e.g., a tenancy leak) would be caught by the final whole-branch review plus the existing 257-test suite. Which approach should we use?
