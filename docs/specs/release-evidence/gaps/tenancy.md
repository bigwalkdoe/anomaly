# Gap closure — tenancy depth

## Audit scope

Audited every API router under `apps/api/src/anomaly_api/routers/`, shared deps/tenancy
helpers (`deps.py`, `tenancy.py`, `assessment.py`), WebSockets (`ws.py`), and worker
execution (`apps/worker/src/anomaly_worker/executor.py`).

Existing controls reused by the audit:

- `accessible_engagement_ids` for engagement-scoped reads and aggregates;
- `child_organization_matches_engagement` / `_sql` to hide child rows whose non-null
  `organization_id` disagrees with their engagement;
- `require_engagement_access` for no-leak 404 semantics (403 only for known members
  with insufficient role);
- admin org-membership scoping on global listings.

## Fixes in this release

- `apps/api/src/anomaly_api/routers/engagements.py`: non-admin `list_engagements`
  always applies an organization predicate; when the caller has no org memberships
  only legacy unscoped (`organization_id IS NULL`) engagements remain visible.
- `apps/api/src/anomaly_api/routers/v1_slice.py`: same fix for `v1_list_engagements`.
- API key endpoints remain user-scoped (never listable/revocable by another user).
- Worker executor propagates the engagement's `organization_id` into evidence,
  findings, runs, and audit records.

## Coverage

- `tests/api/test_tenancy_isolation_full.py`: non-admin listing org scoping, no-org
  fallback, API-key cross-user isolation, tag org scoping, upload cross-tenant 404,
  run WebSocket 4404, worker executor org propagation.
- `tests/api/test_tenancy_isolation.py`, `tests/api/test_v1_tenant_isolation.py`,
  `tests/api/test_ws_notifications.py`, `tests/api/test_rbac.py` cover the remaining
  cross-tenant and role boundaries.

Residual: any future export surface must apply the same engagement/org predicates
(see [exports.md](exports.md)).
