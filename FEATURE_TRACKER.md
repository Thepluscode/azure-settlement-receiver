# Feature tracker

Lifecycle: PLANNED → IN PROGRESS → DEPLOYED → VERIFIED. VERIFIED needs
evidence from Azure, not local runs. All data is SYNTHETIC.

| Feature | Status | Evidence | Gap |
|---|---|---|---|
| Bicep infrastructure (Flex Consumption, Storage, App Insights, identity) | IN PROGRESS | `az bicep build` exit 0, lint clean (2 Dec 2026) | Never deployed: no Azure subscription |
| Health endpoint `GET /api/health` | IN PROGRESS | Local Core Tools: HTTP 200 (2 Dec 2026) | Not deployed |
| Settlement receiver `POST /api/v1/settlement-instructions` | IN PROGRESS | 64 tests; ACN-signed vector; ACN's response-binding check: no mismatches; 8 mutations caught; local host + Azurite demo (docs/BUILD_NOTES.md, Phase 2) | Not deployed; managed-identity table access untested; ACN adapter end to end is Phase 3 |
| Recovery lookup by idempotency key | PLANNED | — | Phase 3 |
| Logic App exception alerts | PLANNED | — | Phase 4 |
| CI/CD, runbook | PLANNED | — | Phase 5 |
