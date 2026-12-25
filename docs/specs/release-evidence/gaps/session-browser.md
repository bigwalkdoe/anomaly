# Gap closure — session/browser hardening

## Current model

- The API issues JWT access/refresh tokens in JSON responses and accepts auth via
  `Authorization: Bearer` headers (WebSockets accept the token query param or Bearer
  header). No auth cookies are set (`Set-Cookie` is not used for sessions), so CSRF
  token machinery is not required for API auth.
- Refresh tokens are rotated on use, stored hashed in the database, and revoked on
  logout.
- The Next.js web client stores `anomaly_token` and `anomaly_refresh_token` in
  `localStorage` (`apps/web/lib/api.ts`, `apps/web/components/AuthContext.tsx`) and
  attaches the access token as `Authorization: Bearer`. This is Bearer-only by design.

## Accepted residual risk

`localStorage` token storage is readable by any XSS on the web origin. Current
mitigations: conservative API CSP, React escaping, and no third-party script tags in
the web app. Move tokens to httpOnly cookies + CSRF protection or an in-memory/BFF
session in a future hardening iteration.

- Owner: web/platform team
- Review date: next release cycle
- Status: accepted residual risk (tracked in release record)

Related test coverage: `tests/api/test_auth.py`, `tests/api/test_mfa.py`,
`tests/api/test_lockout.py`, `tests/api/test_ws_auth_no_token.py`.
