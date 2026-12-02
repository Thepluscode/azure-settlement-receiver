# Azure Settlement Receiver

A small, real Azure integration that implements the settlement-instruction
contract the existing agent-clearing-network (ACN) code already speaks.
Built as portfolio evidence for Azure Functions, Logic Apps and
infrastructure as code — by completing a real integration, not by
inventing a new product.

## What this is

ACN's `HttpTrustLedgerAdapter` posts signed settlement instructions to a
receiver at `POST /api/v1/settlement-instructions` — a receiver that was
never implemented, so production ACN refuses simulated settlement. This
project builds that receiver on Azure:

- **Azure Functions (Python, Flex Consumption)** — the receiver.
- **Table Storage** — an append-only evidence log, keyed by idempotency key.
- **Logic App (Consumption)** — exception alerts when an instruction fails
  validation or delivery goes unknown (Phase 4).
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

**Phase 1 — foundations and IaC skeleton (this commit).** Repo layout,
Bicep for the storage account, Flex Consumption plan, function app and
Application Insights, plus a placeholder health endpoint so the deployed
app has something to answer. No settlement-instruction logic exists yet.

- Phase 2 — the receive function (contract checks, signature verification,
  idempotency, append-only store).
- Phase 3 — recovery lookup by idempotency key, end-to-end test against
  the unmodified ACN adapter.
- Phase 4 — Logic App exception alerts.
- Phase 5 — CI/CD, support runbook, write-up.

See `docs/BUILD_NOTES.md` for the exact API versions used, where they
were verified, and the open questions for Phase 2.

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
.venv/bin/pip install -r src/requirements.txt
# local.settings.json is gitignored, so a fresh clone has none — create it
cat > src/local.settings.json <<'EOF'
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "UseDevelopmentStorage=true",
    "FUNCTIONS_WORKER_RUNTIME": "python"
  }
}
EOF

# Run (Azurite stores its data outside the repo)
azurite --silent --location /tmp/azurite &
cd src && PATH=../.venv/bin:$PATH func start --python
```

In another terminal:

```bash
curl http://localhost:7071/api/health
```

Expected: HTTP 200 with the same JSON shown under "Verify the deploy"
below. `UseDevelopmentStorage=true` points the host at Azurite;
`local.settings.json` is local-only and never committed.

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

Expected (Phase 1 placeholder):

```json
{"status": "ok", "service": "azure-settlement-receiver", "phase": 1, "contract": "not-implemented"}
```

## Delete everything (one command)

```bash
az group delete --name rg-settlement-receiver --yes --no-wait
```

Deleting the resource group removes every resource this project creates.
The project costs nothing while idle after teardown.

## Cost

Designed to be £0. Flex Consumption includes a free grant of 250,000
executions and 100,000 GB-seconds per month (verified 2 Dec 2026); a
portfolio project sending test instructions uses a small fraction of
that. Table Storage and a Consumption Logic App at this volume cost
pennies at most. The older Consumption plan figures (1 million
executions, 400,000 GB-seconds) are now labelled legacy by Microsoft,
and Linux Consumption retires 30 September 2028 — which is why this
project specifies Flex Consumption from the start. A £1 budget alert is
a planned guardrail (see `docs/BUILD_NOTES.md`); a budget alert warns,
it does not stop spending — the real protection is usage staying inside
the free grant, plus teardown above.

## Phase 1 evidence check

- [ ] `bicep build infra/main.bicep` passes clean (no errors, no warnings).
- [ ] First deploy from code succeeds; health endpoint answers.
- [ ] Resource group deleted, then redeployed from code; health endpoint
      answers again (proves the infrastructure really is code).
- [ ] Deployment outputs saved in the repo (see `docs/`).

## Repo layout

```
.
├── infra/
│   ├── main.bicep          # All Azure resources (resource-group scope)
│   ├── main.bicepparam     # Pinned parameters: uksouth, Python 3.11
│   └── main.json           # Compiled ARM template (committed for portal deploys)
├── src/
│   ├── function_app.py     # Phase 1 placeholder: GET /api/health (v2 model)
│   ├── host.json
│   ├── requirements.txt
│   └── local.settings.json # Local-only; never deployed, never committed
├── tests/                  # pytest tests arrive in Phase 2
└── docs/
    └── BUILD_NOTES.md      # API versions, verification sources, open questions
```
