# Gap closure — monitoring and backup/recovery

## Monitoring baseline

- Liveness/readiness: `GET /api/health`, version via `GET /api/version`.
- Prometheus metrics: `GET /api/metrics`, gated by `ANOMALY_METRICS_AUTH_REQUIRED=true`
  in production (anonymous rejected, non-admin 403, admin 200).
- Structured request IDs (`X-Request-ID`) and API request count/duration metrics.
- Docker Compose healthchecks for Postgres, Redis, MinIO.

## Daily/Weekly operational checks

See `docs/PRODUCTION_READINESS.md` "Operational verification": daily health/failed-run
rate/queue depth/alert delivery; weekly audit review, backup confirmation, and
`alembic check` drift check; monthly config/TLS expiry review.

## Backup and restore procedure

1. **PostgreSQL:** `pg_dumpall -U anomaly > backup.sql` (or `docker exec` against the
   postgres container); restore with `psql -U anomaly < backup.sql` into a clean
   instance, then `alembic upgrade head` if needed (should be no-op at head).
2. **MinIO:** snapshot the `/data` volume (or `mc mirror` to backup bucket); restore
   volume contents before starting MinIO.
3. **Drill:** quarterly restore into a scratch environment, run
   `alembic heads`/`alembic check`, verify row counts and evidence object checksums via
   `/api/evidence/{id}/integrity`.

Last local restore/migration drill reference:
`docs/specs/release-evidence/migration/restore-test.md` (clean Postgres 16,
`alembic upgrade head` through `d4e5f6a7b8c9`, `alembic check` clean, zero seed rows).

## Automation owner / residual

Automation of scheduled backups and alert routing is deployment-specific and not
shipped as a managed service in this repository; deployment operators must wire it via
their scheduler/monitoring stack using the procedures above. Owner: platform/ops team;
review: next release.
