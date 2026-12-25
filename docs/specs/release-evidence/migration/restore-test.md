# Migration & data gate — restore / downgrade strategy

## Seed/demo data check

Verification query against the production DB path (fresh Postgres 16, `alembic upgrade head` applied):

```sql
SELECT 'runs' AS t, count(*) FROM runs
UNION ALL SELECT 'engagements', count(*) FROM engagements
UNION ALL SELECT 'organizations', count(*) FROM organizations
UNION ALL SELECT 'users', count(*) FROM users
UNION ALL SELECT 'findings', count(*) FROM findings
UNION ALL SELECT 'evidence', count(*) FROM evidence
UNION ALL SELECT 'audit_logs', count(*) FROM audit_logs;
```

Result: all counts `0`. No seed/demo data present in the migrated schema.
No `INSERT INTO` seed rows exist in any Alembic migration under `packages/core/alembic/versions/`.

## Downgrade strategy (unnamed-FK historical migration)

`alembic downgrade base` currently fails:

```
cannot drop table organizations because other objects depend on it
DETAIL: constraint fk_runs_organization_id on table runs depends on table organizations
constraint fk_findings_organization_id on table findings depends on table organizations
constraint fk_reports_organization_id on table reports depends on table organizations
constraint fk_audit_logs_organization_id on table audit_logs depends on table organizations
constraint fk_approvals_organization_id on table approvals depends on table organizations
```

Root cause: historical downgrade migrations drop `organizations` before the child tables that reference it via FK (`runs`, `findings`, `reports`, `audit_logs`, `approvals`). PostgreSQL blocks the drop because dependent objects still exist.

Strategy:
1. Do not run destructive `downgrade base` against production without a full backup first.
2. For a full teardown, drop dependent tables first (`runs`, `findings`, `reports`, `audit_logs`, `approvals`, ...), then `organizations`, then remaining tables — or use `DROP TABLE ... CASCADE` at the top level.
3. Preferred long-term fix: make each downgrade `op.drop_table(..., ...)` cascade-safe or reorder dependent-table drops before their parents. This is additive-safe and does not affect the upgrade path.
4. On representative environments, verify `alembic upgrade head` → `alembic check` → (optional scoped downgrade to a known revision) → `alembic upgrade head` round-trips cleanly before any release that touches migrations.

Restore point: none needed for production (no seed/demo data); the canonical restore is `alembic upgrade head` from a clean database backed up by `pg_dump` of `postgres_data` volume.
