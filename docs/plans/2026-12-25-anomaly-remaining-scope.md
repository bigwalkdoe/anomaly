# Anomaly — Remaining Scope Plan

**Date:** 2026-12-25  
**Branch:** `anomaly-remaining-scope` (off `main`)  
**Status:** Track A complete (A1–A5 done 2026-12-25). Track B not started.

## Overview

This plan covers all remaining work after production-readiness closure. It is divided into two tracks:

- **Track A — Operational Hardening**: close the remaining operational hardening gaps (items 1–5 from the roadmap).
- **Track B — Platform Expansion**: new product features (items 6–12 from the roadmap).

Each item is independently executable. Track A should be completed before Track B begins.

---

## Track A — Operational Hardening

### A1. Audit log retention period ✅

*Implemented:* `audit_log_retention_days` in settings + purge in `purge_expired_records`; 4 tests pass. Commit `36c828e`.

**Goal:** Add configurable retention + purge to audit logs (currently only evidence/reports have retention).

**Files:**
- `packages/core/src/anomaly_core/models/audit_log.py` — verify `created_at` column exists
- `packages/core/src/anomaly_core/retention.py` — add `audit_days` purge to `purge_expired_records`
- `packages/core/src/anomaly_core/config.py` — add `audit_log_retention_days: int = 0` (disabled by default)
- `apps/worker/src/anomaly_worker/tasks.py` — already calls `purge_expired_records` (no change needed)
- `tests/core/test_retention.py` — add audit retention test cases
- `docs/specs/release-evidence/gaps/` — update evidence-integrity.md

**Acceptance criteria:**
- `purge_expired_records` deletes audit logs older than `audit_log_retention_days` when > 0
- Disabled by default (0 = no purge)
- Worker cron already calls it; no new cron needed
- Tests cover enabled/disabled/zero behavior

**Estimated effort:** Small (1–2 hours)

---

### A2. Object-store migration ✅

*Implemented:* `evidence_migration.migrate_inline_evidence` (idempotent, dry-run), worker cron 04:00, API `POST /api/evidence/migrate`. Commit `61154b7`.

**Goal:** Move legacy inline evidence into MinIO; add lifecycle rules for object cleanup.

**Files:**
- `packages/core/src/anomaly_core/runner.py` — ensure all evidence artifacts go to object storage
- `apps/api/src/anomaly_api/routers/evidence.py` — add migration endpoint or background job
- `apps/worker/src/anomaly_worker/tasks.py` — add `migrate_inline_evidence_task`
- `apps/worker/src/anomaly_worker/main.py` — add cron for migration
- `tests/api/test_evidence.py` — add migration test

**Acceptance criteria:**
- Inline evidence (storage_key without bucket/object_name) gets migrated to MinIO
- Migrated records get bucket/object_name/storage_backend metadata
- Migration is idempotent (re-running doesn't duplicate)
- Old inline data is not deleted until migration is verified

**Estimated effort:** Medium (4–6 hours)

---

### A3. Operator cancel endpoint ✅

*Implemented:* `cancel_requested` column + migration, `POST /api/runs/{id}/cancel` (v2) and `POST /api/runs/{id}/cancel` (v1 envelope), executor polls DB and exits 130. Commit `6d13c40`.

**Goal:** Persisted cancel trigger so operators can cancel a running job via API; wire into `Run` model + executor.

**Files:**
- `packages/core/src/anomaly_core/models/run.py` — add `cancel_requested: bool = False` column + migration
- `packages/core/alembic/versions/` — additive migration for cancel_requested
- `apps/api/src/anomaly_api/routers/runs.py` — add `POST /api/runs/{id}/cancel` endpoint
- `apps/api/src/anomaly_api/routers/v1_slice.py` — add v1 cancel endpoint
- `apps/worker/src/anomaly_worker/executor.py` — check `cancel_requested` in `_wait_for_container` loop; create `threading.Event` from DB flag
- `apps/worker/src/anomaly_worker/tasks.py` — pass cancel event to executor
- `tests/api/test_runs.py` — cancel endpoint tests
- `tests/core/test_runner_containment.py` — cancel propagation test

**Acceptance criteria:**
- `POST /api/runs/{id}/cancel` sets `cancel_requested=True` and returns 202
- Worker picks up cancellation within 1 second (polls DB every 500ms)
- Cancelled run ends with exit_code 130 and `status=cancelled`
- Only pending/running runs can be cancelled (queued → cancelled, running → cancelled)
- Admin/pentester roles can cancel; client_viewer cannot

**Estimated effort:** Medium (4–6 hours)

---

### A4. Session cookie migration ✅

*Implemented:* httpOnly/Secure-lax cookies on login/register/refresh/logout, Bearer fallback, web client uses `credentials: include` and drops `localStorage`. Commit `677b69d`.

**Goal:** Move JWT from `localStorage` to httpOnly cookies + CSRF protection in the web client.

**Files:**
- `apps/api/src/anomaly_api/routers/auth.py` — set httpOnly cookies on login/refresh; remove tokens from JSON response (or keep for backward compat)
- `apps/api/src/anomaly_api/middleware.py` — add CSRF token validation middleware
- `apps/web/lib/api.ts` — remove localStorage token storage; use cookies automatically
- `apps/web/components/AuthContext.tsx` — remove localStorage calls; rely on cookies
- `tests/api/test_auth.py` — cookie-based auth tests
- `tests/security/test_auth_security.py` — CSRF tests

**Acceptance criteria:**
- Login sets httpOnly, Secure, SameSite=Strict cookies for access/refresh tokens
- API reads tokens from cookies when present (fallback to Bearer header for API clients)
- CSRF token issued as non-httpOnly cookie; validated on state-changing requests
- Web UI works without localStorage token storage
- Existing Bearer-header API clients continue to work

**Estimated effort:** Large (8–12 hours)

---

### A5. Authenticated runtime QA automation ✅

*Implemented:* Playwright suite `apps/web/e2e/auth.spec.ts` (5 tests, all passing against live API+web). Commit `2a1e3ec`.

**Goal:** Playwright E2E tests for authenticated routes (theme toggle, accessibility, responsive, error/empty states).

**Files:**
- `apps/web/e2e/` — new Playwright test directory
- `apps/web/playwright.config.ts` — Playwright configuration
- `apps/web/package.json` — add Playwright dependency
- `.github/workflows/ci.yml` — add E2E job

**Acceptance criteria:**
- Playwright runs against a real API + web UI (docker-compose or CI services)
- Tests cover: login flow, engagement list, run creation, evidence upload, report generation
- Tests cover: theme toggle persistence, responsive breakpoints, error states
- Tests run in CI with screenshots on failure

**Estimated effort:** Large (8–12 hours)

---

## Track B — Platform Expansion

### B1. Asset intelligence ✅ *implemented*

Implemented in commit `95dab61`: `Asset` model (ip/hostname/port/service/version/protocol/tags/metadata, first_seen/last_seen, source_run_id, unique on engagement+ip+port), migration `c3c6c2a96960`, router `/api/engagements/{id}/assets` (CRUD + filter by ip/hostname/service), `/api/assets/{id}` (get/update/delete), and `/api/engagements/{id}/assets/discover` (auto-create from run targets, idempotent). Web page `/assets`. 5 API tests pass. Upgrade/downgrade verified on a fresh DB.

**Estimated effort:** Large (12–16 hours)

---

### B2. Defensive workflows ✅

*Implemented:* `Incident`/`IncidentEvent` models + migration `1b52545983d5` (clean upgrade+downgrade, single head); forward-only status workflow open→investigating→contained→resolved→closed with `resolved_at` stamping and 409 on invalid transitions; incident CRUD (pentester-enforced), timeline/audit trail endpoints, `POST /api/incidents/{id}/status`; defensive response templates endpoint (`/api/incidents/templates`); web-ready (typecheck clean). 4 new tests pass. Commit upcoming.

**Goal:** Incident response and defensive playbooks.

**Files:**
- `packages/core/src/anomaly_core/models/incident.py` — Incident model (title, severity, status, engagement_id, description, timeline)
- `packages/core/src/anomaly_core/alembic/versions/` — migration
- `apps/api/src/anomaly_api/routers/incidents.py` — CRUD + status transition endpoints
- `apps/web/app/incidents/` — incident management page
- `tests/api/test_incidents.py` — incident tests

**Acceptance criteria:**
- Incidents linked to engagements and findings
- Status workflow: open → investigating → contained → resolved
- Timeline/audit trail per incident
- Defensive playbooks (response templates)

**Estimated effort:** Large (12–16 hours)

---

### B3. Full vulnerability lifecycle ✅

*Implemented:* `FindingStatus` extended with `verified`/`risk_accepted`; forward-only transition rules (`ALLOWED_TRANSITIONS`/`can_transition`); SLA due dates per severity (`sla_due_at`); remediation/verification timestamps (`remediated_at`/`verified_at`); `POST /api/findings/{id}/verify`; `GET /api/engagements/{id}/findings/metrics` (MTTR, remediation rate, SLA compliance); migration `781faf32869b` (verified upgrade+downgrade on clean DB, single head). 5 new lifecycle tests pass. Commit `9141122`/`671b9de`.

**Goal:** Status transitions, SLA tracking, remediation verification.

**Files:**
- `packages/core/src/anomaly_core/models/vulnerability.py` — enhance Finding model or create Vulnerability model with lifecycle fields
- `apps/api/src/anomaly_api/routers/findings.py` — add status transition endpoints (open → confirmed → remediated → verified)
- `apps/api/src/anomaly_api/routers/vulnerabilities.py` — add SLA tracking, remediation verification
- `tests/api/test_vulnerabilities.py` — lifecycle tests

**Acceptance criteria:**
- Finding status transitions with role enforcement
- SLA tracking (days to remediate by severity)
- Remediation verification (re-scan confirmation)
- Vulnerability metrics (MTTR, remediation rate)

**Estimated effort:** Medium (6–8 hours)

---

### B4. Workflow engine ✅ *implemented*

Implemented in commit below: `Workflow`/`WorkflowStep`/`WorkflowRun` models (`packages/core/src/anomaly_core/models/workflow.py`), migration `11d44a4c3a97`, router `/api/workflows` (CRUD + `/execute` with state tracking and conditional branching) and `/api/workflows/runs/{id}`. Conditional branching supports `{"finding_severity": "high"}` gates on the engagement's highest finding severity and `{"field","op","value"}` gates on the previous step result. Templates via `is_template`. 7 API tests pass. *(Note: step execution records inline results deterministically; wiring external tool execution through the worker task is the follow-up.)*

---

### B5. Richer AI governance ✅ *implemented*

Implemented: `AISession` (per engagement/user, token metering: prompt/completion/total, cost_usd_cents, request_count, idempotency) and `AISuggestion` (tool/reason/params/priority/risk_level/status pending_approval|accepted|rejected, decided_by/at/note) in `models/ai_session.py`, migration `27dcf3f345e0`. Router `/api/ai/sessions` (create/get/list), `/sessions/{id}/suggest` (runs suggest_tools, meters usage, persists suggestions; low/medium auto-accept, high/critical → pending_approval), and `/sessions/{id}/suggestions/{sid}/decide` (accept/reject; admin 403 required for high/critical). 5 API tests pass. *(External provider execution unchanged; metering records reported usage.)*

**Files:**
- `packages/ai/src/anomaly_ai/` — session management, token metering
- `packages/core/src/anomaly_core/models/ai_session.py` — AISession model
- `apps/api/src/anomaly_api/routers/ai.py` — enhance with session/metering endpoints
- `tests/ai/test_ai.py` — session/metering tests

**Acceptance criteria:**
- AI sessions tracked per engagement/user
- Token usage metered and attributed
- Policy-gated AI actions (admin approval for risky suggestions)
- AI audit trail (what was suggested, what was accepted)

**Estimated effort:** Medium (8–10 hours)

---

### B6. Compliance mappings ✅

*Implemented:* `ComplianceFramework`/`Control`/`FindingControlMapping` models + migration `107d7b1cd3ac` (clean upgrade+downgrade); default frameworks seeded (NIST CSF 2.0, CIS Controls v8, OWASP Top 10 2021); `compliance_for_engagement` coverage/gap computation; router `compliance.py` with list frameworks/controls, map/unmap finding→controls (pentester-enforced), and engagement coverage/gap scoring; web page `apps/web/app/compliance/page.tsx`. 3 new tests pass (seed, map/coverage/unmap/idempotent, validation). Commit `74f7f73`.

**Goal:** Control frameworks (NIST, CIS, OWASP) mapped to findings.

**Files:**
- `packages/core/src/anomaly_core/models/compliance.py` — ComplianceFramework, Control, FindingControlMapping models
- `packages/core/src/anomaly_core/alembic/versions/` — migration
- `apps/api/src/anomaly_api/routers/compliance.py` — CRUD + mapping endpoints
- `apps/web/app/compliance/` — compliance dashboard page
- `tests/api/test_compliance.py` — compliance tests

**Acceptance criteria:**
- Pre-loaded frameworks (NIST CSF, CIS Controls, OWASP Top 10)
- Map findings to controls
- Compliance score per engagement/framework
- Gap analysis (which controls have no findings)

**Estimated effort:** Medium (8–10 hours)

---

### B7. Billing/entitlements

**Goal:** Subscriptions, quotas, usage metering.

**Files:**
- `packages/core/src/anomaly_core/models/billing.py` — Subscription, Plan, UsageRecord models
- `packages/core/src/anomaly_core/alembic/versions/` — migration
- `apps/api/src/anomaly_api/routers/billing.py` — subscription management, usage endpoints
- `apps/web/app/billing/` — billing page
- `tests/api/test_billing.py` — billing tests

**Acceptance criteria:**
- Plan definitions (free, pro, enterprise)
- Usage quotas (max engagements, runs, AI tokens per plan)
- Usage metering and enforcement (reject when quota exceeded)
- Subscription lifecycle (trial, active, cancelled)

**Estimated effort:** Large (16–20 hours)

---

## Execution order (recommended)

1. **Track A first** (operational hardening) — A1, A3, A5 are smallest and most self-contained
2. **Track B** (platform expansion) — B3 (vulnerability lifecycle) builds on existing findings; B6 (compliance) builds on findings + B3; B7 (billing) is last

## Total estimated effort

- Track A: ~36–48 hours
- Track B: ~88–110 hours
- **Total: ~124–158 hours**