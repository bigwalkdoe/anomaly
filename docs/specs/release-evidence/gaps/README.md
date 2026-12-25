# README known-gaps closure evidence

| README gap | Status | Evidence |
|---|---|---|
| Tenancy depth | Closed for shipped API/WebSocket/worker surfaces | [tenancy.md](tenancy.md) |
| Complete governed execution | Closed for shipped execution entry points + hardened runner containment | [governed-execution.md](governed-execution.md) |
| Evidence/report integrity | Object-store checksum verification + retention wiring shipped; audit retention remains an accepted residual risk | [evidence-integrity.md](evidence-integrity.md) |
| Production hardening | Ops policies/runbooks documented; accepted residuals tracked with owner + review date | [session-browser.md](session-browser.md), [dependency-security-sla.md](dependency-security-sla.md), [monitoring-backup.md](monitoring-backup.md), [runtime-qa.md](runtime-qa.md) |
| Exports surface | No export router exists in this codebase | [exports.md](exports.md) |
