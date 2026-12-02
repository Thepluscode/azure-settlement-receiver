# Build notes — Phase 1 (2 Dec 2026)

Authoring and validation notes for the Phase 1 skeleton. Nothing here
was deployed: there are no Azure credentials on this machine, no repo
was created, nothing was pushed.

## Bicep API versions used (and where each was verified)

Every resource shape and API version below was checked against live
Microsoft documentation on 2 Dec 2026 — none was taken from memory.

| Resource | API version | Verified against |
|---|---|---|
| `Microsoft.OperationalInsights/workspaces` | `2025-07-01` | ARM template reference, Resource format section shows `2026-03-01` as latest; `2025-07-01` is the stable REST API version (Workspaces Create Or Update) and the ASO reference generated from `stable/2025-07-01`. Chosen as the recent stable, not the newest. |
| `Microsoft.Insights/components` | `2020-02-02` | Microsoft Learn Flex Consumption Bicep quickstart and the Azure Quickstart Template `function-app-flex-managed-identities/main.bicep` (master, read 2 Dec 2026). Still the latest stable for this type. |
| `Microsoft.Storage/storageAccounts` | `2025-01-01` | ARM template reference version list (lists `2026-09-01` down to `2023-05-01`); `2025-01-01` is a recent stable, non-preview version. The quickstart uses `2023-05-01`; the properties used here are unchanged between the two. |
| `Microsoft.ManagedIdentity/userAssignedIdentities` | `2024-11-30` | ARM template reference change log: latest stable (later versions are `-preview`). The quickstart uses `2023-01-31`; same resource shape. |
| `Microsoft.Authorization/roleAssignments` | `2022-04-01` | Microsoft Learn quickstart; still the latest stable. |
| `Microsoft.Web/serverfarms` | `2025-03-01` | ARM template reference, Resource format section shows `Microsoft.Web/serverfarms@2025-03-01`. SKU `FC1` / tier `FlexConsumption` confirmed in the Learn article "Automate function app resource deployment". |
| `Microsoft.Web/sites` | `2025-03-01` | ARM template reference, Resource format section shows `Microsoft.Web/sites@2025-03-01`. `functionAppConfig` (with `deployment.storage`, `runtime`, `scaleAndConcurrency`) confirmed present in the `2025-03-01` type definition on the same page (`FunctionAppConfig`, `FunctionsDeploymentStorageAuthentication` — auth types `SystemAssignedIdentity`, `UserAssignedIdentity`, `StorageAccountConnectionString`). |

The Flex Consumption shape (plan SKU `FC1` / `FlexConsumption`,
`reserved: true`, Linux `functionapp` kind, `functionAppConfig` with a
`blobContainer` deployment store authenticated by user-assigned managed
identity, `runtime: { name: 'python', version: '3.11' }`,
`scaleAndConcurrency: { maximumInstanceCount: 100,
instanceMemoryMB: 2048 }`) follows the Microsoft Learn quickstart
"Create your function app resources in Azure using Bicep" and its
Azure Quickstart Template, read in full on 2 Dec 2026. The quickstart
itself pins `2024-04-01` for the two `Microsoft.Web` types; this file
uses `2025-03-01`, the version the template reference documents as
current, after confirming `functionAppConfig` exists in it.

Role definition GUIDs (fixed, published by Microsoft; copied from the
same quickstart): Storage Blob Data Owner
`b7e6dc6d-f1e8-4753-8033-0f276bb0955b`, Storage Blob Data Contributor
`ba92f5b4-2d11-453d-a403-e96b0029c9fe`, Storage Queue Data Contributor
`974c5e8b-45b9-4653-ba55-5f855dd0fb88`, Storage Table Data Contributor
`0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3`, Monitoring Metrics Publisher
`3913510d-42f4-4e42-8a64-420c390055eb`.

## Flex Consumption SKU / tier values

- Plan: `Microsoft.Web/serverfarms`, `kind: 'functionapp'`,
  `sku: { name: 'FC1', tier: 'FlexConsumption' }`,
  `properties: { reserved: true }` (Linux — required).
- Function app: `kind: 'functionapp,linux'`, identity user-assigned.
- Instance memory 2048 MB, maximum 100 instances (quickstart defaults;
  Flex allows 512 / 2048 / 4096 MB).

## Decisions made in Phase 1

- **Resource-group scope.** `targetScope = 'resourceGroup'`; the group
  is assumed to exist (created with `az group create`). The template
  never creates the group, so `az group delete` removes everything in
  one command. This matches the Microsoft Learn quickstart pattern.
- **Region.** The template defaults `location` to the resource group
  location; `infra/main.bicepparam` pins `uksouth`.
- **Naming.** `resourceToken = toLower(uniqueString(resourceGroup().id))`
  — stable for a given resource group, so delete-and-redeploy recreates
  the same names. Storage account `st<token>` (15 chars, lowercase,
  within the 3–24 limit); function app `func-<token>`; plan
  `plan-<token>`; App Insights `appi-<token>`; Log Analytics
  `log-<token>`; identity `uai-<token>`; deployment container
  `app-package-<app>-<token7>` (38 chars, within the 63 limit).
- **Evidence table created now.** The `evidence` table exists from
  Phase 1 so the store is real, but no function writes to it until
  Phase 2. PartitionKey / RowKey design is a Phase 2 decision.
- **Application Insights telemetry: connection string, not managed
  identity (for now).** The quickstart uses
  `APPLICATIONINSIGHTS_AUTHENTICATION_STRING` with the user-assigned
  identity. Its exact documented value could not be recovered on
  2 Dec 2026: every Microsoft source the crawler returned shows the
  value redacted (`Authorization=<redacted>`), including the raw
  quickstart template file. Rather than guess the value, Phase 1 sets
  `APPLICATIONINSIGHTS_CONNECTION_STRING` from
  `applicationInsights.properties.ConnectionString` — the standard,
  documented setting, resolved at deploy time (no secret in code) —
  and omits `DisableLocalAuth` on the component (key-based ingestion
  is local auth; disabling it would break connection-string telemetry).
  Moving to the managed-identity auth string is a Phase 5 hardening
  step, once its exact value is confirmed from an unredacted source
  (for example the deployed app's settings in the portal).
- **Python v2 programming model.** Verified against current Microsoft
  Learn samples and `func init` output: `function_app.py` with
  `func.FunctionApp(http_auth_level=...)` and `@app.route`, no
  `function.json`. The placeholder is a single anonymous `GET /api/health`.
- **No budget resource in Bicep.** A £1 budget alert is a planned
  guardrail, not part of the Phase 1 skeleton; it belongs with the
  Cost Management setup in a later phase (and a budget alert warns —
  it does not stop spending).

## Validation performed on this machine (2 Dec 2026)

- Bicep CLI 0.49.2 (downloaded from the official GitHub release,
  `~/workspace/tools/bicep`).
- `bicep build infra/main.bicep` — exit 0, no errors, no warnings
  (linter included). Produced `infra/main.json` (16,251 bytes).
- `bicep lint infra/main.bicep` — exit 0, no diagnostics.
- `bicep build-params infra/main.bicepparam --outfile
  infra/main.parameters.json` — exit 0 (parameters validated:
  uksouth, python, 3.11, 100, 2048). The generated parameters file
  was then deleted: it is a regenerable artefact, and the default
  `build-params` output name (`main.json`) would overwrite the
  compiled template — always pass `--outfile` with a distinct name.
- `python3 -m py_compile src/function_app.py` — OK.
- `host.json` and `local.settings.json` parsed as valid JSON.
- Compiled `main.json` inspected: all 16 resources present
  (storage + blob container + evidence table, plan FC1/FlexConsumption,
  function app python 3.11, 5 role assignments, Log Analytics, App
  Insights, user-assigned identity, app settings incl.
  `APPLICATIONINSIGHTS_CONNECTION_STRING` and the managed-identity
  storage settings).

## NOT verified (cannot be verified from this machine)

- **The deployment itself.** No Azure credentials exist here and no
  deploy was attempted. `bicep build` proves the template is
  well-formed against the Bicep type system; it does not prove Azure
  accepts it. The Phase 1 evidence check (deploy → delete → redeploy)
  still has to run against the real subscription.
- **The placeholder function running.** `py_compile` proves the file
  parses; it does not prove the Functions host loads it (the
  `azure-functions` package is not installed here). First deploy is
  the check.

## Open questions for Phase 2 (answered below, in "Phase 2")

1. **Signature verification key distribution.** The receiver must verify
   a `SignedBlock`'s signature against the key named by `keyId`. Where
   does the receiver get ACN's public key(s)? Options: a Key Vault
   secret the deployer provisions, an app setting holding the public
   key (public keys are not secret, but rotation needs a story), or
   reusing ACN's own verifier code. Decide before writing the receive
   function — it determines whether Key Vault enters the Bicep.
2. **Hash algorithm.** The receiver recomputes the hash over the
   payload — which hash, over which canonical form? Must match ACN's
   `canonical_json` / Authority Core exactly (see ADR-0005: NFC
   normalisation, sorted keys, tight separators). Read ACN's verifier
   before implementing; do not guess.
3. **Application Insights auth string.** See the telemetry decision
   above — confirm the exact `APPLICATIONINSIGHTS_AUTHENTICATION_STRING`
   value from an unredacted source if moving off the connection string.
4. **Budget alert.** Add the £1 budget (Cost Management) in a later
   phase, or set it manually in the portal after the first deploy.
5. **Evidence table keys.** PartitionKey / RowKey design for the
   append-only log (idempotency key as RowKey is the obvious shape;
   confirm the partition strategy supports the Phase 3 lookup pattern).

# Build notes — Phase 2 (2 Dec 2026)

The interface is specified in `docs/CONTRACT.md`. It was implemented from
the sender's (ACN's) contract document and code, read without changes; exact
provenance is kept privately because that repository is not public.

## Phase 1 open questions — answers

1. **Key distribution.** App setting `ACN_TRUSTED_KEYS`, in the public key
   registry format given in `docs/CONTRACT.md`. Public keys are not secret,
   so no Key Vault. Each id is re-derived from its key at load and a
   mismatch refuses to start. Empty or missing means every request gets 503
   (fails closed). Keys in the request are never trusted. Rotation: add the
   new key to the registry; the sender never re-signs stored instructions,
   so old keys stay until their instructions are settled.
2. **Hash and canonical form.** SHA-256 over the canonical bytes defined in
   `docs/CONTRACT.md` (sorted keys, compact separators, ASCII escaping). The
   hash covers `payload` only. **Correction:** the Phase 1 note said "NFC
   normalisation (ADR-0005)". That was wrong: the sender applies no Unicode
   normalisation on this path, and the receiver follows the sender's actual
   behaviour.
5. **Evidence table keys.** One partition (`settlement-v1`); two entities per
   instruction written in one entity-group transaction: RowKey
   `key-<sha256(idempotencyKey)>` and `id-<sha256(instructionId)>`. Hashing
   keeps RowKeys inside Table Storage's character rules for any key a sender
   can produce, and makes the Phase 3 by-key lookup a point read.

## Phase 2 decisions

- **Status `HELD`, never `SETTLED`.** The sender treats `SETTLED` as final
  (it closes the case and commits funds it had reserved). This receiver moves
  no money, so it answers `HELD`, which the sender accepts as not final and
  keeps polling. Every response also carries `"execution": "none"`.
- **Response binding.** Responses carry `requestHash`, `instructionId`,
  `idempotencyKey`, `amount` and `beneficiary` from the verified payload — the
  fields the sender compares against its stored request. A replay returns the
  stored response, not a recomputed one.
- **Anonymous auth level.** The sender sends no function key and refuses
  endpoint URLs with query strings. Authenticity is the Ed25519 signature.
- **Settleable decisions.** Only `FULFILLED` and `PARTIALLY_FULFILLED`;
  action only `RELEASE` — the only values the sender settles.
- **Status codes.** See `docs/CONTRACT.md`. The sender treats any non-2xx as
  delivery-unknown and recovers through the by-key lookup (Phase 3).
- **Dependencies pinned:** azure-functions 1.26.0, azure-data-tables 12.7.0,
  azure-identity 1.27.1, cryptography 50.0.2 (versions installed and tested).
- **Bicep.** New app settings `EVIDENCE_TABLE_ENDPOINT`, `EVIDENCE_TABLE_NAME`,
  `AZURE_CLIENT_ID` (the existing user-assigned identity, which already holds
  Storage Table Data Contributor) and `ACN_TRUSTED_KEYS` from the new
  `acnTrustedKeys` parameter (default empty: fails closed). `main.json`
  regenerated with az bicep 0.46.1; build exit 0, lint no diagnostics.

## Phase 2 verification (local, 2 Dec 2026)

- `pytest tests`: 64 passed. Integration tests start their own in-memory
  Azurite on a free port.
- **Independent vector:** `tests/fixtures/acn_signed_vector.SYNTHETIC.json`
  was produced by the sender's own signing code, not this repo's, using a
  throwaway key (only its public half is in the file). The payload has
  unsorted keys and non-ASCII text. The receiver reproduces the sender's
  canonical bytes exactly and returns the sender's own hash as `requestHash`.
- **The sender's verdict on the responses:** the receiver's 201 and replay
  200 bodies were checked with the sender's own response-binding check: no
  mismatches for either. `HELD` is in the sender's accepted status set.
- **Mutation checks** (green baseline each time, sources restored
  byte-identical): disabling signature verification, the hash check, the
  replay hash comparison, key sorting, ASCII escaping, the evidence-digest
  rule or the hostile-JSON catch, or replacing the atomic transaction with
  two upserts, each fails its target test (tool verdict BLAST_RADIUS: the
  target test failed, along with others).
- **Hostile JSON:** a 5,000-digit integer (`ValueError`) and 8,000-deep
  nesting (`RecursionError`) crashed the parser before the fix — a 500 for
  any caller. Both now return 400 `invalid_json`. The catch around the hash
  step is defensive only: on CPython 3.11 nothing that parses can make
  `json.dumps` recurse too deeply (probed: parsing fails from depth 1000 first).
- **Runtime demo** through Core Tools 4.17.0 + Azurite 3.38.0: the
  sender-signed instruction got 201 `HELD`; replay 200 with the same
  `externalReference`; tampered amount 400 `hash_mismatch`; missing contract
  header 400; exactly two rows in the `evidence` table.

## Known limits

- Stored `envelope` / `response` JSON is ASCII-escaped, so non-ASCII text
  grows up to 6× (`\uXXXX`). The 16 KiB body cap still fits one Table string
  property for realistic payloads (<1 KiB), but the margin is smaller than
  the code comment implies for an all-non-ASCII payload.

## NOT verified

- **Azure deploy.** No subscription; nothing deployed. Managed-identity
  access from the function to the table (`ManagedIdentityCredential` with
  `AZURE_CLIENT_ID`) is untested — Azurite uses a connection string.
- **The sender's HTTP client end to end.** Phase 2 used the sender's signed
  output, not the sender's HTTP client calling this receiver. That is
  Phase 3, with the by-key GET.
- **Checks needing the financial authority's records** (amount vs decision,
  currency vs obligation, beneficiary vs supplier, decision version,
  approval, finality): NOT IMPLEMENTED.

## Open questions for Phase 3

1. The by-key route is `GET /api/v1/settlement-instructions/by-key/{key}` with
   the key fully URL-encoded; confirm the Functions host delivers an encoded
   `:` and `/` intact in the route parameter.
2. Decide how Phase 3 runs the sender's HTTP client against this receiver
   without depending on the sender's full environment.

# Build notes — Phase 3 (2 Dec 2026)

## What was added

`GET /api/v1/settlement-instructions/by-key/{key}`: a point read of the
`key-<sha256>` entity, returning the stored original response, 404, or 503.

## Route decoding (probed on Core Tools 4.17.0, not assumed)

The host percent-decodes route parameters **except `%2F`**, which it leaves
encoded: `%3A`→`:`, `%25`→`%`, `%20`→space, but `%2F`→`%2F`. So `a/b` sent
as `a%2Fb` arrives as `a%2Fb`, the same as a key that literally contains
`%2F`. Fix: map `%2F` (any case) back to `/` on lookup, and refuse keys that
contain a literal `%2F` at submit (422), so the mapping is exact. Whether
Azure's front end decodes the same way is NOT verified (no subscription).

## Verification (local)

- `pytest tests`: 80 passed (new: lookup found/404/503, slash key, route
  mapping, key acceptance, `%2F` refusal).
- **End to end with the sender's unmodified HTTP adapter** against the real
  Functions host + in-memory Azurite, sender's own signer, throwaway key:
  23/23 checks. Covered: submit → `HELD` and binding check clean, lookup
  returns the original, resubmit returns the original — for keys with `:`,
  `/`, `%`, space, `?#&=+`; **lost response** (a proxy lets the receiver
  commit, then drops the reply): the adapter raises delivery-unknown, the
  lookup finds the committed instruction, the retry adopts it with the same
  `externalReference`; unknown key → none; forged signature → 401 and
  nothing stored; literal `%2F` key → 422. The harness imports the sender's
  private code, so it is kept privately, not in this repo.
- **The harness can fail:** with the `%2F` mapping removed it reported
  1 failure (lookup of the `/` key); restored byte-identical, then green.

## Known limits

- **The lookup is unauthenticated** (the sender's client sends no
  credentials). Anyone holding a key can read amount, beneficiary and
  instruction ID. Synthetic data only; a real deployment needs caller auth or
  network restriction. The key is logged with `%r` so a crafted key cannot
  forge log lines.

## Found, not fixed here

- The sender's HTTP client cannot send a non-ASCII `Idempotency-Key` header
  (client-side encode error before any request). Sender-side limit; noted in
  `docs/CONTRACT.md`.

## NOT verified

- Azure deploy, managed identity, Azure's route decoding.
- The sender's scheduled reconcile loop driving the lookup on its own (the
  adapter methods it calls were exercised directly).

# Build notes — Phase 4 (2 Dec 2026)

## Design

Receiver log line → Application Insights `traces` → log search alert
(`scheduledQueryRules`, every 15 min, split by `event`) → action group →
Consumption Logic App (`infra/alert-workflow.json`) → optional webhook.

- **Alert from telemetry, not from the function.** The receiver code is
  unchanged. Both endpoints are anonymous, so a direct call per rejection
  would let anyone turn junk requests into billed Logic App runs and
  webhook spam; the alert aggregates per window instead.
- **Events:** `rejected`, `conflict`, `unavailable` (no trust root or
  store: 503), `lookup` (the sender is recovering from delivery unknown),
  `lookup_missing` (it recovered and nothing was recorded), and unhandled
  `exception`s. Matched on the message prefix, and `found=False` on the
  suffix: the lookup line carries a caller-chosen key, which is logged
  before `found`, so a crafted key cannot fake a missing lookup.
- **Sampling fixed:** `host.json` excluded only `Request`, so traces and
  exceptions could be sampled away and the alert would miss them. Now
  `Request;Exception;Trace` (semicolon list, per the host.json reference).
- **No API connections.** Teams/Office 365 connectors need portal consent;
  the workflow uses a Request trigger and one HTTP action. The webhook URL
  is a `@secure()` parameter, passed to the workflow as `SecureString`, and
  the HTTP action's inputs are hidden from run history (`secureData`). The
  body is `{"text": ...}` with event name and count only, never keys or IDs.
- **Email** is optional (`alertEmail`, set at deploy time). The action group
  sends it from Azure Monitor's own address, so no sending mailbox or
  Office 365 connection is needed; only the recipient.
- **Rejections now log the key:** `settlement.rejected ... idempotencyKey=%r`,
  taken from the unverified header, escaped and capped at 200 characters, so
  an operator following the alert can find the sender's record. The webhook
  body still carries no key: it is attacker-chosen text and the alert is
  aggregated, so the key is read in Application Insights, not in the alert.
- **Cost switch:** `enableExceptionAlerts` (see README, Cost).

## API versions (checked against Microsoft Learn template reference, 2 Dec 2026)

| Resource | Version | Note |
|---|---|---|
| `Microsoft.Insights/scheduledQueryRules` | `2023-12-01` | Stable; `criteria.allOf[].dimensions` with Include/`*`. 2026-03-01 also exists. |
| `Microsoft.Insights/actionGroups` | `2023-01-01` | Newest stable listed; `logicAppReceivers` has `callbackUrl`, `resourceId`, `useCommonAlertSchema`. |
| `Microsoft.Logic/workflows` | `2019-05-01` | Accepted by the Bicep type check; definition schema `2016-06-01`. |

The rule is scoped to the Application Insights component, so the query
uses its table names (`traces.message`, `exceptions`), not the workspace
names (`AppTraces`).

## Verification (local)

- `az bicep build` exit 0 with empty output; `az bicep lint` exit 0. The
  compiled template has the three new resources, the query verbatim, the
  webhook parameter as `securestring`, and no output carrying the callback
  URL.
- `pytest tests`: 86 passed. `tests/test_alerting.py` drives the real
  handlers and checks the log lines start with the names the query filters
  on, that the query's filter list is exactly those names, that a key
  containing ` found=False` cannot fake a missing lookup, that traces and
  exceptions are excluded from sampling, and that the workflow hides its
  inputs and names no identifiers.
- **Mutation checks** (green baseline, restored byte-identical): renaming
  the conflict event, dropping `lookup_missing` or `conflict` from the
  query filter, re-enabling trace sampling, moving the key to the end of
  the lookup line, removing `secureData`, logging the rejected key unescaped
  or uncapped — each fails a test. The first
  version of the query test missed the `lookup_missing` drop (the name
  also appears on the `iff` line); it now compares the filter list exactly.
- The end-to-end harness (sender's unmodified adapter, local host) still
  passes 23/23 with the new `host.json`; its host log shows the rejection
  lines with the escaped key.

## NOT verified (no Azure subscription)

- The KQL running against real telemetry, and whether Python worker logs
  arrive in `traces` with the message text unchanged.
- The Logic App expressions over a real common-alert-schema payload (the
  workflow definition is untyped in Bicep, so the build checks nothing in
  it), the webhook post, and the alert firing and resolving at all.
- Azure accepting the deployment.
