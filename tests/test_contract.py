"""Pure contract checks. No storage. All data SYNTHETIC."""

from __future__ import annotations

import copy
import json

import pytest
from conftest import headers, payload

from settlement_contract import (
    MAX_BODY_BYTES,
    Rejection,
    canonical_json,
    load_trusted_keys,
    verify_request,
)


def _body(envelope: dict) -> bytes:
    return json.dumps(envelope).encode()


def _reject(code: str, hdrs: dict, body: bytes, keys) -> Rejection:
    with pytest.raises(Rejection) as caught:
        verify_request(hdrs, body, keys)
    assert caught.value.code == code, caught.value
    return caught.value


# ---------- Independent evidence: ACN's own signer produced this ----------


def test_acn_vector_canonical_bytes_match_acn(acn_vector):
    # ACN wrote canonicalBytes with its own canonical_json; non-ASCII and unsorted keys included.
    assert canonical_json(acn_vector["envelope"]["payload"]).decode() == acn_vector["canonicalBytes"]


def test_acn_vector_verifies(acn_vector):
    keys = load_trusted_keys(json.dumps(acn_vector["publicKeyRegistry"]))
    envelope = acn_vector["envelope"]
    verified = verify_request(
        headers(envelope["payload"]["idempotencyKey"]), _body(envelope), keys
    )
    assert verified.request_hash == envelope["hash"]  # hash computed by ACN, not by us
    assert verified.key_id == envelope["keyId"]


def test_acn_vector_verifies_with_lowercase_header_names(acn_vector):
    keys = load_trusted_keys(json.dumps(acn_vector["publicKeyRegistry"]))
    envelope = acn_vector["envelope"]
    hdrs = {k.lower(): v for k, v in headers(envelope["payload"]["idempotencyKey"]).items()}
    verify_request(hdrs, _body(envelope), keys)


# ---------- Every rejection path, each from a request that otherwise passes ----------


@pytest.fixture
def acn(acn_vector):
    keys = load_trusted_keys(json.dumps(acn_vector["publicKeyRegistry"]))
    envelope = copy.deepcopy(acn_vector["envelope"])
    return keys, envelope, headers(envelope["payload"]["idempotencyKey"])


def test_wrong_contract_header(acn):
    keys, envelope, hdrs = acn
    _reject("contract_header", {**hdrs, "ACN-Settlement-Contract": "signed-request-v2"}, _body(envelope), keys)


def test_missing_contract_header(acn):
    keys, envelope, hdrs = acn
    del hdrs["ACN-Settlement-Contract"]
    _reject("contract_header", hdrs, _body(envelope), keys)


def test_missing_idempotency_header(acn):
    keys, envelope, hdrs = acn
    del hdrs["Idempotency-Key"]
    _reject("idempotency_header", hdrs, _body(envelope), keys)


def test_idempotency_header_differs_from_payload(acn):
    keys, envelope, hdrs = acn
    _reject("idempotency_header", {**hdrs, "Idempotency-Key": "other"}, _body(envelope), keys)


def test_body_too_large(acn):
    keys, envelope, hdrs = acn
    _reject("body_too_large", hdrs, b" " * (MAX_BODY_BYTES + 1), keys)


def test_not_json(acn):
    keys, _, hdrs = acn
    _reject("invalid_json", hdrs, b"{not json", keys)


def test_not_utf8(acn):
    keys, _, hdrs = acn
    _reject("invalid_json", hdrs, b'{"payload": "\xff"}', keys)


def test_duplicate_json_key_rejected(acn):
    keys, envelope, hdrs = acn
    body = _body(envelope)[:-1] + b', "hash": "sha256:00"}'
    _reject("duplicate_json_key", hdrs, body, keys)


@pytest.mark.parametrize("constant", [b"NaN", b"Infinity", b"-Infinity"])
def test_nan_and_infinity_rejected(acn, constant):
    keys, envelope, hdrs = acn
    body = _body(envelope)[:-1] + b', "x": ' + constant + b"}"
    _reject("invalid_json_number", hdrs, body, keys)


@pytest.mark.parametrize(
    "body",
    [
        b'{"payload": {"a": ' + b"9" * 5000 + b'}, "signature": "", "keyId": "", "hash": ""}',
        b"[" * 8000 + b"]" * 8000,
        b'{"payload": ' + b"[" * 8000 + b"]" * 8000 + b', "signature": "", "keyId": "", "hash": ""}',
    ],
    ids=["5000-digit-integer", "deep-array", "deep-payload"],
)
def test_hostile_json_is_rejected_not_crashed(acn, body):
    keys, _, hdrs = acn
    assert len(body) <= MAX_BODY_BYTES
    _reject("invalid_json", hdrs, body, keys)


@pytest.mark.parametrize("field", ["signature", "keyId", "hash"])
def test_non_string_envelope_field(acn, field):
    keys, envelope, hdrs = acn
    envelope[field] = 123
    _reject("envelope_invalid", hdrs, _body(envelope), keys)


def test_payload_not_object(acn):
    keys, envelope, hdrs = acn
    envelope["payload"] = ["not", "an", "object"]
    _reject("envelope_invalid", hdrs, _body(envelope), keys)


def test_extra_envelope_field(acn):
    keys, envelope, hdrs = acn
    envelope["publicKey"] = "attacker-supplied"
    _reject("envelope_invalid", hdrs, _body(envelope), keys)


def test_missing_envelope_field(acn):
    keys, envelope, hdrs = acn
    del envelope["hash"]
    _reject("envelope_invalid", hdrs, _body(envelope), keys)


def test_envelope_not_object(acn):
    keys, _, hdrs = acn
    _reject("envelope_invalid", hdrs, b"[]", keys)


def test_hash_does_not_cover_payload(acn):
    keys, envelope, hdrs = acn
    envelope["payload"]["amount"]["value"] = "999.00"  # tampered, hash left as ACN wrote it
    _reject("hash_mismatch", hdrs, _body(envelope), keys)


def test_tampered_payload_with_recomputed_hash_fails_signature(acn):
    from settlement_contract import sha256_json

    keys, envelope, hdrs = acn
    envelope["payload"]["amount"]["value"] = "999.00"
    envelope["hash"] = sha256_json(envelope["payload"])  # attacker fixes the hash
    _reject("signature_invalid", hdrs, _body(envelope), keys)


def test_unknown_key_id(acn):
    keys, envelope, hdrs = acn
    envelope["keyId"] = "ed25519:AAAAAAAAAAAAAAAA"
    _reject("unknown_key", hdrs, _body(envelope), keys)


def test_valid_signature_from_untrusted_key(acn, signer):
    keys, envelope, hdrs = acn
    forged = signer.envelope(envelope["payload"])  # correctly signed, but not by ACN
    _reject("unknown_key", hdrs, _body(forged), keys)


def test_untrusted_signature_under_trusted_key_id(acn, signer):
    keys, envelope, hdrs = acn
    forged = signer.envelope(envelope["payload"])
    forged["keyId"] = envelope["keyId"]  # claims ACN's key id
    _reject("signature_invalid", hdrs, _body(forged), keys)


@pytest.mark.parametrize("signature", ["not base64 !!", "AAAA", ""])
def test_malformed_signature(acn, signature):
    keys, envelope, hdrs = acn
    envelope["signature"] = signature
    _reject("signature_invalid", hdrs, _body(envelope), keys)


# ---------- Payload rules (signed by a test key; canonicalisation not under test here) ----------


def _signed(signer, body_payload):
    keys = load_trusted_keys(signer.registry)
    return keys, _body(signer.envelope(body_payload)), headers(body_payload.get("idempotencyKey") or "k")


def test_test_signer_baseline_passes(signer):
    keys, body, hdrs = _signed(signer, payload())
    verify_request(hdrs, body, keys)


@pytest.mark.parametrize(
    "overrides, code",
    [
        ({"evidenceDigest": ""}, "evidence_digest_absent"),
        ({"evidenceDigest": "sha256:XYZ"}, "evidence_digest_absent"),
        ({"decision": "REJECTED"}, "payload_invalid"),
        ({"action": "REFUND"}, "payload_invalid"),
        ({"beneficiary": ""}, "payload_invalid"),
        ({"instructionId": 7}, "payload_invalid"),
        ({"amount": {"value": "0.00", "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": "-1.00", "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": "1.001", "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": "NaN", "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": "abc", "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": 350.0, "currency": "GBP"}}, "amount_invalid"),
        ({"amount": {"value": "1.00", "currency": "gbp"}}, "amount_invalid"),
        ({"amount": {"value": "1.00", "currency": "GBP", "fx": "1"}}, "amount_invalid"),
        ({"decisionVersion": 1}, "payload_invalid"),
        ({"idempotencyKey": "obl_1%2Fdecision"}, "payload_invalid"),
        ({"idempotencyKey": "obl_1%2fdecision"}, "payload_invalid"),
    ],
)
def test_payload_rules(signer, overrides, code):
    keys, body, hdrs = _signed(signer, payload(**overrides))
    _reject(code, hdrs, body, keys)


def test_missing_payload_field(signer):
    body_payload = payload()
    del body_payload["evidenceDigest"]
    keys, body, hdrs = _signed(signer, body_payload)
    _reject("payload_invalid", hdrs, body, keys)


# ---------- Trust root ----------


@pytest.mark.parametrize("raw", [None, "", '{"version": 1, "keys": {}}', '{"version": 2, "keys": {}}', "[]"])
def test_trust_root_fails_closed(raw):
    with pytest.raises(ValueError):
        load_trusted_keys(raw)


def test_trust_root_rejects_mismatched_key_id(signer):
    registry = json.loads(signer.registry)
    pem = next(iter(registry["keys"].values()))
    with pytest.raises(ValueError):
        load_trusted_keys(json.dumps({"version": 1, "keys": {"ed25519:wrongwrongwrong0": pem}}))


@pytest.mark.parametrize(
    "key", ["obl_1:decision:1", "tenant/obl_1", "a%b", "a b", "Zoë", "?#&=+"]
)
def test_keys_with_slash_percent_space_unicode_are_accepted(signer, key):
    keys, body, hdrs = _signed(signer, payload(idempotencyKey=key))
    verify_request(hdrs, body, keys)


@pytest.mark.parametrize(
    "received, key",
    [
        ("obl_1:decision:1", "obl_1:decision:1"),
        ("tenant%2Fobl_1", "tenant/obl_1"),  # host leaves %2F encoded
        ("tenant%2fobl_1", "tenant/obl_1"),
        ("a%b", "a%b"),  # host decodes %25 to %
    ],
)
def test_key_from_route_inverts_host_decoding(received, key):
    from settlement_contract import key_from_route

    assert key_from_route(received) == key
