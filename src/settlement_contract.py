"""ACN signed-request-v1 settlement contract: pure validation, no I/O.

Specified in docs/CONTRACT.md. Canonical bytes: sorted keys, compact
separators, Python ``json``'s ASCII escaping, no Unicode normalisation. Checks run in a fixed order and the first
failure wins, so a rejection always names one reason.

What this module can verify from the instruction alone: headers, envelope
shape, payload hash, Ed25519 signature against an independently provisioned
key, payload field shapes. What it cannot verify (no TrustLedger records here):
amount against the clearing decision, currency against the obligation,
beneficiary against the supplier, superseded decision version, approval state,
settlement finality. Those are NOT IMPLEMENTED — see docs/BUILD_NOTES.md.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CONTRACT_HEADER_VALUE = "signed-request-v1"
# ponytail: one Table Storage string property holds at most 32K UTF-16 chars;
# 16 KiB of body keeps the stored envelope well inside that. ACN payloads are <1 KiB.
MAX_BODY_BYTES = 16 * 1024

ENVELOPE_FIELDS = frozenset({"payload", "signature", "keyId", "hash"})
PAYLOAD_FIELDS = frozenset(
    {
        "instructionId",
        "clearingCaseId",
        "obligationId",
        "decision",
        "action",
        "amount",
        "beneficiary",
        "idempotencyKey",
        "evidenceDigest",
    }
)
# The only decisions the sender settles (docs/CONTRACT.md).
SETTLEABLE_DECISIONS = frozenset({"FULFILLED", "PARTIALLY_FULFILLED"})
ACTIONS = frozenset({"RELEASE"})
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_SIGNATURE_BYTES = 64
# The Functions host percent-decodes route parameters except %2F, so a key
# containing '/' and one containing a literal '%2F' would arrive identically
# at the lookup route. Forbidding the literal makes the mapping exact.
_ENCODED_SLASH = re.compile(r"%2f", re.IGNORECASE)


def key_from_route(raw: str) -> str:
    """Invert the host's route decoding for an idempotency key (see above)."""
    return _ENCODED_SLASH.sub("/", raw)


@dataclass(eq=False)  # not frozen: tooling assigns __traceback__ on exceptions
class Rejection(Exception):
    status: int
    code: str
    detail: str


@dataclass(frozen=True)
class VerifiedInstruction:
    payload: dict[str, Any]
    signature: str
    key_id: str
    request_hash: str


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha256_json(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value)).hexdigest()


def key_id(public_key: Ed25519PublicKey) -> str:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return "ed25519:" + base64.urlsafe_b64encode(raw[:12]).decode().rstrip("=")


def load_trusted_keys(raw: str | None) -> dict[str, Ed25519PublicKey]:
    """Parse the public key registry format: {"version": 1, "keys": {id: pem}}.

    Fails closed: no registry, an empty registry, a non-Ed25519 key or an id that
    does not match its key all raise. Keys never come from the request.
    """
    if not raw:
        raise ValueError("ACN_TRUSTED_KEYS is not set; refusing to verify anything")
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"version", "keys"} or data["version"] != 1:
        raise ValueError("ACN_TRUSTED_KEYS must be ACN's registry format, version 1")
    keys: dict[str, Ed25519PublicKey] = {}
    for identifier, pem in data["keys"].items():
        parsed = serialization.load_pem_public_key(pem.encode())
        if not isinstance(parsed, Ed25519PublicKey) or key_id(parsed) != identifier:
            raise ValueError(f"Trusted key {identifier!r} does not match its Ed25519 key")
        keys[identifier] = parsed
    if not keys:
        raise ValueError("ACN_TRUSTED_KEYS contains no keys")
    return keys


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise Rejection(400, "duplicate_json_key", f"Duplicate JSON key {name!r}")
        result[name] = value
    return result


def _reject_constant(name: str) -> Any:
    raise Rejection(400, "invalid_json_number", f"{name} is not valid JSON")


def _decode_signature(signature: str) -> bytes:
    try:
        standard = signature.replace("-", "+").replace("_", "/")
        decoded = base64.b64decode(standard, validate=True)
    except (binascii.Error, ValueError):
        raise Rejection(401, "signature_invalid", "Signature is not base64url") from None
    if len(decoded) != _SIGNATURE_BYTES:
        raise Rejection(401, "signature_invalid", "Signature is not 64 bytes")
    return decoded


def _require_string(payload: dict[str, Any], field: str) -> str:
    value = payload[field]
    if not isinstance(value, str) or not value.strip():
        raise Rejection(422, "payload_invalid", f"{field} must be a non-empty string")
    return value


def _validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != PAYLOAD_FIELDS:
        missing = sorted(PAYLOAD_FIELDS - set(payload))
        extra = sorted(set(payload) - PAYLOAD_FIELDS)
        raise Rejection(422, "payload_invalid", f"Payload fields differ: missing={missing} extra={extra}")
    for field in ("instructionId", "clearingCaseId", "obligationId", "beneficiary", "idempotencyKey"):
        _require_string(payload, field)
    if _ENCODED_SLASH.search(payload["idempotencyKey"]):
        raise Rejection(
            422,
            "payload_invalid",
            "idempotencyKey must not contain '%2F': the lookup URL could not tell it from '/'",
        )
    if payload["decision"] not in SETTLEABLE_DECISIONS:
        raise Rejection(422, "payload_invalid", "decision is not a settleable clearing decision")
    if payload["action"] not in ACTIONS:
        raise Rejection(422, "payload_invalid", "action must be RELEASE")
    digest = payload["evidenceDigest"]
    if not isinstance(digest, str) or not _DIGEST.match(digest):
        raise Rejection(422, "evidence_digest_absent", "evidenceDigest must be sha256:<64 hex>")
    amount = payload["amount"]
    if not isinstance(amount, dict) or set(amount) != {"value", "currency"}:
        raise Rejection(422, "amount_invalid", "amount must be {value, currency}")
    if not isinstance(amount["currency"], str) or not _CURRENCY.match(amount["currency"]):
        raise Rejection(422, "amount_invalid", "currency must be three uppercase letters")
    if not isinstance(amount["value"], str):
        raise Rejection(422, "amount_invalid", "amount.value must be a decimal string")
    try:
        value = Decimal(amount["value"])
    except InvalidOperation:
        raise Rejection(422, "amount_invalid", "amount.value is not a decimal") from None
    if not value.is_finite() or value <= 0 or value.as_tuple().exponent < -2:
        raise Rejection(422, "amount_invalid", "amount.value must be positive with at most 2 decimals")


def verify_request(
    headers: dict[str, str],
    body: bytes,
    trusted_keys: dict[str, Ed25519PublicKey],
) -> VerifiedInstruction:
    """Run every check the receiver can make, in order. Raises Rejection."""
    lowered = {name.lower(): value for name, value in headers.items()}
    if lowered.get("acn-settlement-contract") != CONTRACT_HEADER_VALUE:
        raise Rejection(400, "contract_header", "ACN-Settlement-Contract must be signed-request-v1")
    header_key = lowered.get("idempotency-key")
    if not header_key:
        raise Rejection(400, "idempotency_header", "Idempotency-Key header is required")
    if len(body) > MAX_BODY_BYTES:
        raise Rejection(413, "body_too_large", f"Body exceeds {MAX_BODY_BYTES} bytes")
    try:
        envelope = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        # ValueError covers JSONDecodeError and Python's int-digit limit;
        # RecursionError covers deep nesting. Either would otherwise be a 500.
        raise Rejection(400, "invalid_json", "Body is not valid UTF-8 JSON") from None
    if not isinstance(envelope, dict) or set(envelope) != ENVELOPE_FIELDS:
        raise Rejection(400, "envelope_invalid", "Body must be exactly {payload, signature, keyId, hash}")
    payload = envelope["payload"]
    if not isinstance(payload, dict):
        raise Rejection(400, "envelope_invalid", "payload must be an object")
    for field in ("signature", "keyId", "hash"):
        if not isinstance(envelope[field], str):
            raise Rejection(400, "envelope_invalid", f"{field} must be a string")
    try:
        request_hash = sha256_json(payload)
    except (ValueError, RecursionError):
        # ponytail: defensive. On CPython 3.11 the parser's depth limit is below
        # json.dumps', so nothing that parses reaches here; kept for other runtimes.
        raise Rejection(400, "envelope_invalid", "payload cannot be canonicalised") from None
    if envelope["hash"] != request_hash:
        raise Rejection(400, "hash_mismatch", "hash does not cover the payload")
    public_key = trusted_keys.get(envelope["keyId"])
    if public_key is None:
        raise Rejection(401, "unknown_key", "keyId is not a trusted ACN key")
    try:
        public_key.verify(_decode_signature(envelope["signature"]), canonical_json(payload))
    except InvalidSignature:
        raise Rejection(401, "signature_invalid", "Signature does not verify") from None
    _validate_payload(payload)
    if payload["idempotencyKey"] != header_key:
        raise Rejection(400, "idempotency_header", "Idempotency-Key header differs from payload")
    return VerifiedInstruction(
        payload=payload,
        signature=envelope["signature"],
        key_id=envelope["keyId"],
        request_hash=request_hash,
    )
