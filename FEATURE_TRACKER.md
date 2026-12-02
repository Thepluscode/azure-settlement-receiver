# Feature tracker

Lifecycle: PLANNED → IN PROGRESS → DEPLOYED → VERIFIED. VERIFIED needs
evidence from Azure, not local runs. All data is SYNTHETIC.

| Feature | Status | Evidence | Gap |
|---|---|---|---|
| Bicep infrastructure (Flex Consumption, Storage, App Insights, identity) | IN PROGRESS | `az bicep build` exit 0, lint clean (2 Dec 2026) | Never deployed: no Azure subscription |
| Health endpoint `GET /api/health` | IN PROGRESS | Local Core Tools: HTTP 200 (2 Dec 2026) | Not deployed |
| Settlement receiver `POST /api/v1/settlement-instructions` | IN PROGRESS | 80 tests; ACN-signed vector; ACN's response-binding check: no mismatches; 8 mutations caught; local host + Azurite demo (docs/BUILD_NOTES.md, Phase 2) | Not deployed; managed-identity table access untested; sender's adapter end to end: see Phase 3 |
| Recovery lookup `GET /api/v1/settlement-instructions/by-key/{key}` | IN PROGRESS | 80 tests; sender's unmodified HTTP adapter end to end on the local host: 23/23 checks incl. lost-response recovery; breaking the `%2F` mapping fails it (docs/BUILD_NOTES.md, Phase 3) | Not deployed |
| Exception alerts (log alert → action group → Logic App → webhook) | IN PROGRESS | `az bicep build`/lint clean; 5 tests pin event names, query filter, sampling exclusion and webhook secrecy, each mutation-checked (docs/BUILD_NOTES.md, Phase 4) | Never deployed: the query, the Logic App and the alert firing are NOT RUN |
| CI/CD, runbook | PLANNED | — | Phase 5 |
