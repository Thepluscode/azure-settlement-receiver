# Azure Settlement Receiver

A small, real Azure integration that implements the settlement-instruction
contract the existing agent-clearing-network (ACN) code already speaks.
Built as portfolio evidence for Azure Functions, Logic Apps and
infrastructure as code — by completing a real integration, not by
inventing a new product.

## What this is

ACN's HTTP settlement adapter posts signed settlement instructions to a
receiver at `POST /api/v1/settlement-instructions` — a receiver that was
never implemented, so production ACN refuses simulated settlement. This
project builds that receiver on Azure:

- **Azure Functions (Python, Flex Consumption)** — the receiver.
- **Table Storage** — an append-only evidence log, keyed by idempotency key.
- **Logic App (Consumption)** — exception alerts when an instruction is
  refused, the receiver is misconfigured, or ACN is recovering from a
  delivery it could not confirm (Phase 4).
- **Bicep** — every resource defined in code; nothing depends on portal clicks.
- **GitHub Actions CI/CD** — test, validate, deploy on merge to main (Phase 5).

## What this is not

- **Not a production system.** A real deployed integration with synthetic
  data and no users.
- **No real money.** Every instruction is synthetic test data. Nothing here
  moves money, and nothing here is TrustLedger — TrustLedger stays as it
  is, ledger as source of truth, execution off in pilot.
- **No production claims.** The receiver is a development integration that
  implements a contract in a test setting.
- **Not Terraform or ARM templates.** Bicep compiles to ARM and is the
  current Microsoft-native route. A Terraform version would be a separate
  follow-on.

## Project status

**Phase 1 — foundations and IaC skeleton.** Bicep for the storage
account, Flex Consumption plan, function app and Application Insights,
plus a health endpoint. Bicep compiles clean; the Azure deploy has NOT
been run yet (no subscription).

**Phase 2 — the receive function (local only).**
`POST /api/v1/settlement-instructions` accepts ACN's `signed-request-v1`
envelope (specified in `docs/CONTRACT.md`), verifies it, and records it in the append-only evidence table.
It answers `HELD` — received and recorded, nothing executed — never
`SETTLED`. Verified locally against Azurite and an envelope signed by
ACN's own signer; NOT yet run in Azure.

What the receiver checks, in order (first failure wins):

| Check | Rejection |
|---|---|
| `ACN-Settlement-Contract: signed-request-v1` and `Idempotency-Key` headers | 400 |
| Body ≤ 16 KiB, strict UTF-8 JSON (no duplicate keys, no NaN/Infinity, no oversized integers or deep nesting) | 413 / 400 |
| Envelope is exactly `{payload, signature, keyId, hash}` | 400 |
| `hash` = SHA-256 of ACN canonical JSON of `payload` | 400 |
| `keyId` is a provisioned ACN key; Ed25519 signature verifies | 401 |
| Payload fields: exact set, settleable decision, `RELEASE`, positive 2-dp amount, three-uppercase-letter currency code, `sha256:` evidence digest | 422 |
| `Idempotency-Key` header equals the payload's key | 400 |
| Idempotency key or instruction ID already used by a different request | 409 |

An identical replay returns the original response (200). Storage is only
touched after the signature verifies.

NOT IMPLEMENTED, because they need TrustLedger's own records, which this
receiver does not have: amount against the clearing decision, currency
against the obligation, beneficiary against the supplier, superseded
decision version, approval state, settlement finality.

**Phase 3 (local, done):** `GET /api/v1/settlement-instructions/by-key/{key}`
returns the stored original response (404 if none). Tested end to end with
ACN's unmodified HTTP adapter against the local Functions host, including a
response lost after commit and recovered by key (`docs/BUILD_NOTES.md`).

**Phase 4 (written, not deployed):** an Azure Monitor log alert over the
receiver's own traces (`settlement.rejected`, `.conflict`, `.unavailable`,
`.lookup`, plus unhandled exceptions), evaluated every 15 minutes and split
by event, calls an action group, which runs a Consumption Logic App that
posts a one-line summary to an optional webhook. No API connections, so
nothing needs portal consent.

- Phase 5 — CI/CD, support runbook, write-up.

See `docs/CONTRACT.md` for the interface and `docs/BUILD_NOTES.md` for API
versions, decisions, verification and the remaining open questions.

## Run locally (free, no Azure subscription)

Runs the function on your machine with Azure Functions Core Tools and
the Azurite storage emulator. This proves the code loads and answers;
it does not prove the Azure deploy (see the next section for that).

Prerequisites: Python 3.11 (the version `infra/main.bicepparam` pins)
and Node.js.

```bash
# One-time setup
npm install -g azure-functions-core-tools@4 azurite
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
# local.settings.json is gitignored, so a fresh clone has none — create it.
# It trusts the SYNTHETIC test key from tests/fixtures (never a real ACN key).
python3 -c 'import json; v = json.load(open("tests/fixtures/acn_signed_vector.SYNTHETIC.json")); json.dump({"IsEncrypted": False, "Values": {"AzureWebJobsStorage": "UseDevelopmentStorage=true", "FUNCTIONS_WORKER_RUNTIME": "python", "EVIDENCE_TABLE_CONNECTION_STRING": "UseDevelopmentStorage=true", "ACN_TRUSTED_KEYS": json.dumps(v["publicKeyRegistry"])}}, open("src/local.settings.json", "w"), indent=2)'

# Run (Azurite stores its data outside the repo)
azurite --silent --location /tmp/azurite &
cd src && PATH=../.venv/bin:$PATH func start --python
```

In another terminal:

```bash
curl http://localhost:7071/api/health

# Send the ACN-signed SYNTHETIC instruction: 201 HELD first, 200 on replay
python3 -c 'import json; print(json.dumps(json.load(open("tests/fixtures/acn_signed_vector.SYNTHETIC.json"))["envelope"]))' > /tmp/acn_body.json
curl -i -X POST http://localhost:7071/api/v1/settlement-instructions \
  -H 'ACN-Settlement-Contract: signed-request-v1' \
  -H 'Idempotency-Key: obl_SYNTHETIC_001:decision:1' \
  --data-binary @/tmp/acn_body.json
```

`UseDevelopmentStorage=true` points the host and the evidence store at
Azurite; `local.settings.json` is local-only and never committed.

Tests (start their own in-memory Azurite on a free port):

```bash
.venv/bin/python -m pytest tests -q
```

## Deploy (from code only)

Prerequisites: Azure CLI (`az`) and an Azure account. Nothing here
signs you in for you — run `az login` yourself first.

```bash
# 1. Create the resource group (UK South). The Bicep template targets
#    this group; it never creates the group itself.
az group create --name rg-settlement-receiver --location uksouth

# 2. Deploy the infrastructure. Parameters are pinned in
#    infra/main.bicepparam (uksouth, Python 3.11, Flex Consumption).
az deployment group create \
  --resource-group rg-settlement-receiver \
  --template-file infra/main.bicep \
  --parameters infra/main.bicepparam

# 3. Deploy the placeholder function code (Azure Functions Core Tools).
#    Use the function app name from the deployment outputs.
cd src
func azure functionapp publish <function-app-name> --python
```

## Verify the deploy

```bash
curl https://<function-app-name>.azurewebsites.net/api/health
```

Expected:

```json
{"status": "ok", "service": "azure-settlement-receiver", "phase": 3, "contract": "signed-request-v1"}
```

The settlement endpoint answers 503 until the `acnTrustedKeys` parameter
is set: with no trusted key it refuses everything.

## Delete everything (one command)

```bash
az group delete --name rg-settlement-receiver --yes --no-wait
```

Deleting the resource group removes every resource this project creates.
The project costs nothing while idle after teardown.

## Cost

Close to £0, not exactly. Flex Consumption includes a free grant of 250,000
executions and 100,000 GB-seconds per month (verified 2 Dec 2026); a
portfolio project sending test instructions uses a small fraction of
that. Table Storage and a Consumption Logic App at this volume cost
pennies at most. **The Phase 4 log alert rule is billed per month while it
exists:** the Azure Monitor pricing page lists $0.50/month at a 15-minute
frequency plus $0.05 per extra time series (one per event name, up to
six), so up to about $0.75/month (read 2 Dec 2026; the page may lag, so
check before relying on it). Deploy with `enableExceptionAlerts=false` to
make it £0: a disabled rule is not billed. The older Consumption plan figures (1 million
executions, 400,000 GB-seconds) are now labelled legacy by Microsoft,
and Linux Consumption retires 30 September 2028 — which is why this
project specifies Flex Consumption from the start. A £1 budget alert is
a planned guardrail (see `docs/BUILD_NOTES.md`); a budget alert warns,
it does not stop spending — the real protection is usage staying inside
the free grant, plus teardown above.

## Phase 1 evidence check

- [x] `bicep build infra/main.bicep` passes clean (no errors, no warnings).
- [ ] First deploy from code succeeds; health endpoint answers.
- [ ] Resource group deleted, then redeployed from code; health endpoint
      answers again (proves the infrastructure really is code).
- [ ] Deployment outputs saved in the repo (see `docs/`).

## Phase 2 evidence check

- [x] Each rejection in the table above has at least one test; 64 tests
      pass (`pytest tests`).
- [x] An envelope signed by ACN's own signing code verifies, and its
      `requestHash` equals the hash ACN computed (frozen SYNTHETIC vector).
- [x] ACN's own response-binding check finds no mismatches in the
      receiver's first and replay responses.
- [x] Idempotency against real Azurite: identical replay returns the
      original; conflicting reuse is 409; 8 concurrent identical POSTs store
      exactly one row pair.
- [x] Eight guards mutation-tested (signature, hash, replay hash, key
      sorting, ASCII escaping, evidence digest, atomic transaction,
      hostile-JSON catch): from a green baseline, each mutation failed its
      target test (tool verdict BLAST_RADIUS — other tests failed too).
- [x] Demonstrated through the real Functions host + Azurite: 201 HELD,
      200 replay, 400 tampered, 400 missing header.
- [ ] Deployed to Azure with managed-identity table access (needs a subscription).

## Repo layout

```
.
├── infra/
│   ├── main.bicep          # All Azure resources (resource-group scope)
│   ├── alert-workflow.json # Logic App definition, loaded by main.bicep
│   ├── main.bicepparam     # Pinned parameters: uksouth, Python 3.11
│   └── main.json           # Compiled ARM template (committed for portal deploys)
├── src/
│   ├── function_app.py     # HTTP routes: health, receiver, by-key lookup (v2 model)
│   ├── settlement_contract.py  # Pure checks: headers, envelope, hash, Ed25519, payload
│   ├── evidence_store.py   # Append-only Table Storage log, atomic idempotency
│   ├── host.json           # Traces and exceptions excluded from sampling (alerts)
│   ├── requirements.txt    # Pinned runtime dependencies
│   └── local.settings.json # Local-only; never deployed, never committed
├── tests/                  # pytest; integration tests start their own Azurite
│   └── fixtures/           # SYNTHETIC envelope signed by ACN's real signer
├── requirements-dev.txt
└── docs/
    ├── CONTRACT.md         # The signed-request-v1 interface, standalone
    └── BUILD_NOTES.md      # API versions, decisions, verification, open questions
```
