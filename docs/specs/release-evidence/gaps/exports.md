# Gap closure — exports surface status

An audit of `apps/api/src/anomaly_api/routers/` found no exports router or export
endpoint. The only export-like operations are report generation/download endpoints
(`/api/reports`, `/api/reports/engagements/{id}/generate`, and v1 report endpoints),
which already enforce engagement access, tenant predicates, and report traceability
(see `tests/api/test_reports_traceability.py` and `tests/api/test_tenancy_isolation.py`).

If an export router is added later, it must apply `accessible_engagement_ids` /
`require_engagement_access` and the child-organization consistency predicate before
returning any engagement-scoped rows. Owner: platform team; no open action today.
