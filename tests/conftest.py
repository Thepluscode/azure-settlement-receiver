"""Shared fixtures. All data here is SYNTHETIC."""

from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from settlement_contract import canonical_json, key_id, sha256_json  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
# Microsoft's published, well-known Azurite development account key. Not a secret.
AZURITE_KEY = "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="


@pytest.fixture(scope="session")
def acn_vector() -> dict:
    """Envelope produced by the sender's own signing code (throwaway key). Independent of our code."""
    return json.loads((FIXTURES / "acn_signed_vector.SYNTHETIC.json").read_text())


class Signer:
    """Signs payloads with a throwaway key using OUR canonical_json.

    Shares a source with the code under test, so it is only used where the check
    is about payload rules, never about canonicalisation (the ACN vector covers that).
    """

    def __init__(self):
        self.private = Ed25519PrivateKey.generate()
        self.key_id = key_id(self.private.public_key())
        pem = self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()
        self.registry = json.dumps({"version": 1, "keys": {self.key_id: pem}})

    def envelope(self, payload: dict) -> dict:
        signature = base64.urlsafe_b64encode(self.private.sign(canonical_json(payload))).decode()
        return {"payload": payload, "signature": signature, "keyId": self.key_id, "hash": sha256_json(payload)}


@pytest.fixture
def signer() -> Signer:
    return Signer()


def payload(**overrides) -> dict:
    base = {
        "instructionId": "sti_SYNTHETIC_100",
        "clearingCaseId": "clr_SYNTHETIC_100",
        "obligationId": "obl_SYNTHETIC_100",
        "decision": "FULFILLED",
        "action": "RELEASE",
        "amount": {"value": "200.00", "currency": "GBP"},
        "beneficiary": "acct_SYNTHETIC_100",
        "idempotencyKey": "obl_SYNTHETIC_100:decision:1",
        "evidenceDigest": "sha256:" + "a" * 64,
    }
    base.update(overrides)
    return base


def headers(key: str) -> dict:
    return {"ACN-Settlement-Contract": "signed-request-v1", "Idempotency-Key": key}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def azurite_tables():
    """A real Azurite table service, in memory, on a free port. Fails if Azurite is missing."""
    port = _free_port()
    process = subprocess.Popen(
        ["azurite-table", "--inMemoryPersistence", "--silent", "--tableHost", "127.0.0.1", "--tablePort", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 20
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            if process.poll() is not None or time.monotonic() > deadline:
                process.kill()
                pytest.fail("Azurite table service did not start (npm install -g azurite)")
            time.sleep(0.2)
    yield (
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
        f"AccountKey={AZURITE_KEY};TableEndpoint=http://127.0.0.1:{port}/devstoreaccount1;"
    )
    process.terminate()
    process.wait(timeout=10)


@pytest.fixture
def receiver(azurite_tables, signer, monkeypatch, request):
    """function_app wired to a fresh Azurite table and the test signer's key."""
    import function_app

    table = "ev" + format(abs(hash(request.node.nodeid)), "x")[:20]
    monkeypatch.setenv("EVIDENCE_TABLE_CONNECTION_STRING", azurite_tables)
    monkeypatch.setenv("EVIDENCE_TABLE_NAME", table)
    monkeypatch.setenv("ACN_TRUSTED_KEYS", signer.registry)
    function_app._trusted_keys.cache_clear()
    function_app._store.cache_clear()
    yield function_app
    function_app._trusted_keys.cache_clear()
    function_app._store.cache_clear()
