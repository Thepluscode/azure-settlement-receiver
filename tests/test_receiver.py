"""Receiver end to end through the function handler against a real Azurite table.

All data SYNTHETIC. Azurite is the storage under test, not a mock.
"""

from __future__ import annotations

import json
import os
import threading

import azure.functions as func
import pytest
from azure.core.exceptions import ResourceNotFoundError
from azure.data.tables import TableServiceClient
from conftest import headers, payload

from evidence_store import PARTITION


def _call(app_module, envelope_or_body, hdrs: dict) -> func.HttpResponse:
    body = envelope_or_body if isinstance(envelope_or_body, bytes) else json.dumps(envelope_or_body).encode()
    handler = app_module.receive_settlement_instruction.build().get_user_function()
    request = func.HttpRequest(
        method="POST", url="/api/v1/settlement-instructions", headers=hdrs, body=body
    )
    return handler(request)


def _rows(azurite_tables: str, table: str) -> list[dict]:
    client = TableServiceClient.from_connection_string(azurite_tables).get_table_client(table)
    try:
        return list(client.query_entities(f"PartitionKey eq '{PARTITION}'"))
    except ResourceNotFoundError:  # table never created: nothing was stored
        return []


def _table() -> str:
    return os.environ["EVIDENCE_TABLE_NAME"]


def test_first_receipt_is_held_with_binding_fields(receiver, signer, azurite_tables):
    p = payload()
    response = _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    assert response.status_code == 201
    body = json.loads(response.get_body())
    assert body["status"] == "HELD"  # never SETTLED: nothing is executed
    assert body["execution"] == "none"
    assert body["externalReference"].startswith("asr_")
    assert body["instructionId"] == p["instructionId"]
    assert body["idempotencyKey"] == p["idempotencyKey"]
    assert body["amount"] == p["amount"]
    assert body["beneficiary"] == p["beneficiary"]
    rows = _rows(azurite_tables, _table())
    assert sorted(r["kind"] for r in rows) == ["idempotency-key", "instruction-id"]


def test_acn_vector_request_hash_round_trips(receiver, acn_vector, azurite_tables, monkeypatch):
    """requestHash in the response equals the hash ACN itself computed."""
    monkeypatch.setenv("ACN_TRUSTED_KEYS", json.dumps(acn_vector["publicKeyRegistry"]))
    receiver._trusted_keys.cache_clear()
    envelope = acn_vector["envelope"]
    response = _call(receiver, envelope, headers(envelope["payload"]["idempotencyKey"]))
    assert response.status_code == 201
    body = json.loads(response.get_body())
    assert body["requestHash"] == envelope["hash"]
    assert body["beneficiary"] == envelope["payload"]["beneficiary"]  # non-ASCII preserved


def test_identical_replay_returns_original(receiver, signer, azurite_tables):
    p = payload()
    first = _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    second = _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    assert (first.status_code, second.status_code) == (201, 200)
    assert json.loads(second.get_body()) == json.loads(first.get_body())
    assert len(_rows(azurite_tables, _table())) == 2  # append-only: no new rows


def test_same_key_different_request_conflicts(receiver, signer, azurite_tables):
    p = payload()
    _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    changed = payload(instructionId="sti_SYNTHETIC_OTHER", amount={"value": "999.00", "currency": "GBP"})
    response = _call(receiver, signer.envelope(changed), headers(changed["idempotencyKey"]))
    assert response.status_code == 409
    rows = _rows(azurite_tables, _table())
    assert len(rows) == 2
    assert all(json.loads(r["response"])["amount"]["value"] == "200.00" for r in rows)  # not overwritten


def test_same_instruction_id_different_key_conflicts(receiver, signer, azurite_tables):
    p = payload()
    _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    changed = payload(idempotencyKey="obl_SYNTHETIC_100:decision:2")
    response = _call(receiver, signer.envelope(changed), headers(changed["idempotencyKey"]))
    assert response.status_code == 409
    assert len(_rows(azurite_tables, _table())) == 2


def test_rejected_request_never_touches_storage(receiver, signer, azurite_tables):
    p = payload()
    envelope = signer.envelope(p)
    envelope["payload"]["amount"]["value"] = "999.00"  # tampered after signing
    response = _call(receiver, envelope, headers(p["idempotencyKey"]))
    assert response.status_code == 400
    assert json.loads(response.get_body())["error"] == "hash_mismatch"
    assert _rows(azurite_tables, _table()) == []


def test_missing_trust_root_fails_closed(receiver, signer, monkeypatch, azurite_tables):
    monkeypatch.delenv("ACN_TRUSTED_KEYS")
    receiver._trusted_keys.cache_clear()
    p = payload()
    response = _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    assert response.status_code == 503
    assert _rows(azurite_tables, _table()) == []


@pytest.mark.parametrize("workers", [8])
def test_concurrent_identical_posts_record_once(receiver, signer, azurite_tables, workers):
    p = payload()
    envelope = signer.envelope(p)
    barrier = threading.Barrier(workers)
    results: list[func.HttpResponse] = []
    lock = threading.Lock()

    def post():
        barrier.wait()
        response = _call(receiver, envelope, headers(p["idempotencyKey"]))
        with lock:
            results.append(response)

    threads = [threading.Thread(target=post) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(results) == workers
    codes = sorted(r.status_code for r in results)
    assert codes == [200] * (workers - 1) + [201], codes
    references = {json.loads(r.get_body())["externalReference"] for r in results}
    assert len(references) == 1  # every caller sees the one stored result
    assert len(_rows(azurite_tables, _table())) == 2


def test_concurrent_conflicting_posts_one_winner(receiver, signer, azurite_tables):
    """Two different requests race for the same idempotency key: exactly one is stored."""
    a = payload(instructionId="sti_SYNTHETIC_A")
    b = payload(instructionId="sti_SYNTHETIC_B", amount={"value": "1.00", "currency": "GBP"})
    barrier = threading.Barrier(2)
    codes: dict[str, int] = {}

    def post(name, p):
        barrier.wait()
        codes[name] = _call(receiver, signer.envelope(p), headers(p["idempotencyKey"])).status_code

    threads = [threading.Thread(target=post, args=args) for args in (("a", a), ("b", b))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(codes.values()) == [201, 409], codes
    rows = _rows(azurite_tables, _table())
    assert len(rows) == 2
    assert len({r["requestHash"] for r in rows}) == 1


def _lookup(app_module, route_key: str) -> func.HttpResponse:
    handler = app_module.get_settlement_by_key.build().get_user_function()
    request = func.HttpRequest(
        method="GET",
        url=f"/api/v1/settlement-instructions/by-key/{route_key}",
        headers={},
        body=b"",
        route_params={"key": route_key},
    )
    return handler(request)


def test_lookup_returns_stored_original(receiver, signer, azurite_tables):
    p = payload()
    first = json.loads(_call(receiver, signer.envelope(p), headers(p["idempotencyKey"])).get_body())
    response = _lookup(receiver, p["idempotencyKey"])
    assert response.status_code == 200
    assert json.loads(response.get_body()) == first  # same externalReference, same binding
    assert len(_rows(azurite_tables, _table())) == 2  # lookup creates nothing


def test_lookup_unknown_key_is_404(receiver, signer, azurite_tables):
    p = payload()
    _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    response = _lookup(receiver, "obl_SYNTHETIC_NEVER:decision:1")
    assert response.status_code == 404
    assert json.loads(response.get_body())["error"] == "not_found"


def test_lookup_of_key_with_slash_as_host_delivers_it(receiver, signer, azurite_tables):
    p = payload(idempotencyKey="tenant/obl_SYNTHETIC_100:decision:1")
    first = json.loads(_call(receiver, signer.envelope(p), headers(p["idempotencyKey"])).get_body())
    response = _lookup(receiver, "tenant%2Fobl_SYNTHETIC_100:decision:1")
    assert response.status_code == 200
    assert json.loads(response.get_body())["externalReference"] == first["externalReference"]


def test_lookup_fails_closed_without_store(receiver, monkeypatch):
    monkeypatch.delenv("EVIDENCE_TABLE_CONNECTION_STRING")
    receiver._store.cache_clear()
    assert _lookup(receiver, "any-key-123").status_code == 503
