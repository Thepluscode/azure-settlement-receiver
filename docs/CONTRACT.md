# Settlement instruction contract — `signed-request-v1`

The interface this receiver implements. It is written to stand on its own:
everything a sender or an independent reviewer needs to produce or check a
request is here. Example values are SYNTHETIC.

## Request

```
POST /api/v1/settlement-instructions
ACN-Settlement-Contract: signed-request-v1
Idempotency-Key: <payload.idempotencyKey>
Content-Type: application/json
```

Body — exactly these four fields:

```json
{
  "payload": {
    "instructionId": "sti_...",
    "clearingCaseId": "clr_...",
    "obligationId": "obl_...",
    "decision": "FULFILLED",
    "action": "RELEASE",
    "amount": {"value": "200.00", "currency": "GBP"},
    "beneficiary": "acct_...",
    "idempotencyKey": "obl_...:decision:1",
    "evidenceDigest": "sha256:<64 lowercase hex>"
  },
  "signature": "<base64url Ed25519 signature>",
  "keyId": "ed25519:<id>",
  "hash": "sha256:<64 lowercase hex>"
}
```

### Payload rules

| Field | Rule |
|---|---|
| `instructionId`, `clearingCaseId`, `obligationId`, `beneficiary`, `idempotencyKey` | Non-empty strings |
| `decision` | `FULFILLED` or `PARTIALLY_FULFILLED` (the only settleable decisions) |
| `action` | `RELEASE` |
| `amount` | Exactly `{value, currency}`; `value` a decimal **string**, positive, at most 2 decimal places; `currency` three uppercase letters |
| `evidenceDigest` | `sha256:` followed by 64 lowercase hex characters |
| `idempotencyKey` (extra) | Must not contain `%2F` (any case): the lookup URL could not tell it from `/` |
| Any other field | Rejected |

## Canonical bytes, hash and signature

**Canonical bytes** of a JSON value are the output of Python's
`json.dumps(value, sort_keys=True, separators=(",", ":"))`: object keys sorted,
no whitespace, and non-ASCII characters escaped as `\uXXXX` (Python's default
`ensure_ascii=True`). No Unicode normalisation is applied.

- `hash` = `"sha256:"` + hex SHA-256 of the canonical bytes of `payload`
  (the payload only, not the envelope).
- `signature` = base64url (with padding) of the 64-byte Ed25519 signature over
  the canonical bytes of `payload`.
- `keyId` = `"ed25519:"` + base64url, padding stripped, of the first 12 bytes
  of the raw 32-byte Ed25519 public key.

The sender signs once, when the instruction is created. Retries and key
rotation never re-sign it.

## Trust root

The receiver verifies only against public keys provisioned out of band, in
this registry format:

```json
{"version": 1, "keys": {"ed25519:<id>": "-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n"}}
```

Each `keyId` must match the key it names (re-derived at load). A key carried
in the request is never trusted. With no registry the receiver refuses
everything.

## Responses

Accepted (201 first receipt, 200 identical replay):

```json
{
  "status": "HELD",
  "externalReference": "asr_<32 hex>",
  "requestHash": "<the request's hash>",
  "instructionId": "<from payload>",
  "idempotencyKey": "<from payload>",
  "amount": {"value": "<from payload>", "currency": "<from payload>"},
  "beneficiary": "<from payload>",
  "receivedAt": "<ISO 8601 UTC>",
  "execution": "none"
}
```

`HELD` means received, verified and recorded; nothing was executed. The
receiver never answers `SETTLED`. A sender must treat `HELD` as not final.
`requestHash`, `instructionId`, `idempotencyKey`, `amount` and `beneficiary`
let the sender bind the response to its exact request. A replay returns the
stored original, including the same `externalReference`.

Rejected (`{"error": "<code>", "detail": "<text>"}`), first failing check wins:

| Status | `error` | Cause |
|---|---|---|
| 400 | `contract_header` | `ACN-Settlement-Contract` missing or not `signed-request-v1` |
| 400 | `idempotency_header` | `Idempotency-Key` missing (checked first), or differs from the payload's (checked after the signature) |
| 413 | `body_too_large` | Body over 16 KiB |
| 400 | `invalid_json` | Not UTF-8 JSON; NaN/Infinity; oversized integer; nesting too deep |
| 400 | `duplicate_json_key` | A JSON object repeats a key |
| 400 | `envelope_invalid` | Not exactly `{payload, signature, keyId, hash}`, or wrong types |
| 400 | `hash_mismatch` | `hash` does not match the payload |
| 401 | `unknown_key` | `keyId` not in the trust root |
| 401 | `signature_invalid` | Signature malformed or does not verify |
| 422 | `payload_invalid` / `amount_invalid` / `evidence_digest_absent` | Payload rules above |
| 409 | `conflict` | The idempotency key or instruction ID is already recorded for a different request |
| 503 | `receiver_unavailable` | No valid trust root or store configured |

A sender should treat any non-2xx as "delivery unknown" and recover by looking
the instruction up by idempotency key, never by creating a second instruction.

## Recovery lookup

```
GET /api/v1/settlement-instructions/by-key/{idempotencyKey}
```

The key is percent-encoded as one path segment (`/` becomes `%2F`). Answers
200 with the stored original response (same body as the first 201, including
`externalReference`), 404 `not_found` when nothing was recorded for the key,
or 503 `receiver_unavailable`. A lookup never creates or changes anything.

**The lookup is unauthenticated.** The sender's client sends no credentials,
so anyone who knows (or guesses) an idempotency key can read that record:
amount, beneficiary, instruction ID. Use unguessable keys, or put the
receiver behind network restrictions, until the contract adds caller auth.

Header values must be ASCII in common HTTP clients, so an `Idempotency-Key`
with non-ASCII characters may never reach the receiver; keep keys ASCII.

## Out of scope for this receiver

Checks that need the financial authority's own records: amount against the
clearing decision, currency against the obligation, beneficiary against the
supplier, superseded decision version, approval state, settlement finality.
