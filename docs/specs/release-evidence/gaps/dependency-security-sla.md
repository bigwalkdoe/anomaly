# Gap closure — dependency/security remediation SLAs

## Continuous scanning in CI

`.github/workflows/ci.yml` runs on every push/PR:

- `lint`: `ruff check .`
- `typecheck`: `mypy packages apps`
- `test`: full pytest suite against Postgres/Redis services
- `sast`: Bandit scan over `packages apps` with JSON artifact
- `dependency-scan`: project-scoped `pip-audit` from `uv export` (editable workspace
  packages skipped), Safety best-effort informational artifact
- `secrets-scan`: gitleaks over full history
- `docker`: runner image build

## Remediation SLAs (platform team)

| Severity (CVSS / scanner) | Acknowledge | Remediate or formally waive |
|---|---|---|
| Critical (9.0–10.0) | 1 business day | 7 calendar days |
| High (7.0–8.9) | 2 business days | 30 calendar days |
| Medium (4.0–6.9) | 5 business days | 90 calendar days |
| Low (0.1–3.9) | Next maintenance window | 180 calendar days |

Exceptions require written risk acceptance with owner and expiry in the release record.
Upgrade cadence: dependency lock refresh monthly and before every release; CI scans must
be green (or waived) on the release commit.

## Verification

Local project-scoped scan evidence is recorded in
`docs/specs/release-evidence/security/dependency-scan.md` (and CI artifacts when run on
GitHub Actions). Owner: platform/security team; review: every release.
