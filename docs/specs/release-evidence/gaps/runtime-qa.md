# Gap closure — authenticated runtime QA

## Completed

- Playwright smoke against the production build (`next start`) captured `/login`,
  `/register`, and the not-found page in light and dark themes (artifacts under
  `.playwright-mcp/` from the earlier QA pass).
- API-level authenticated flows are covered end-to-end by pytest against real
  PostgreSQL/Redis/MinIO: registration/login/refresh/logout, MFA setup and login,
  lockout, engagement CRUD/scope, governed runs + idempotency replay, evidence upload
  and integrity, reports, WebSockets, and cross-tenant isolation.

## Remaining authenticated browser QA

Full browser automation across authenticated routes/data states (theme toggle
persistence, contrast/accessibility, responsive behavior, error/loading/empty states)
is not fully automated in this repository. Owner: frontend/platform team; review: next
release cycle; status: accepted residual risk in release record.

The manual/automated checklist remains in `TASKS.md` under P1 "Comprehensive runtime
visual/functional QA (web)".
