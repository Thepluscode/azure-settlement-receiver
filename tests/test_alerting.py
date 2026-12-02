"""Phase 4: the exception alert keys on the receiver's log event names.

The alert query (infra/main.bicep) and the function's log lines must agree, or
alerts silently stop firing. Event names are hard-coded here, independently of
both sides. All data SYNTHETIC.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from conftest import headers, payload
from test_receiver import _call, _lookup

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ("rejected", "conflict", "unavailable", "lookup", "lookup_missing")


def _settlement_events(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("settlement.")]


def test_alert_query_covers_every_event_name():
    bicep = (ROOT / "infra" / "main.bicep").read_text()
    assert 'message startswith "settlement."' in bicep
    assert '" found=False"' in bicep
    filtered = re.search(r"\| where event in \(([^)]*)\)", bicep)
    assert filtered, "event filter missing from the alert query"
    assert set(re.findall(r'"([a-z_]+)"', filtered.group(1))) == set(EVENTS)


def test_receiver_emits_the_event_names_the_alert_matches(receiver, signer, caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    p = payload()
    _call(receiver, signer.envelope(p), headers(p["idempotencyKey"]))
    _call(receiver, signer.envelope({**p, "amount": {"value": "999.00", "currency": "GBP"}}), headers(p["idempotencyKey"]))
    _call(receiver, b"{", headers("any-key-123"))
    _lookup(receiver, p["idempotencyKey"])
    _lookup(receiver, "obl_SYNTHETIC_NEVER:decision:1")
    monkeypatch.delenv("ACN_TRUSTED_KEYS")
    receiver._trusted_keys.cache_clear()
    _call(receiver, b"{}", headers("any-key-123"))

    messages = _settlement_events(caplog)
    assert any(m.startswith("settlement.conflict ") for m in messages)
    assert any(m.startswith("settlement.rejected ") for m in messages)
    assert any("idempotencyKey='any-key-123'" in m for m in messages if m.startswith("settlement.rejected "))
    assert any(m.startswith("settlement.unavailable") for m in messages)
    assert any(m.startswith("settlement.lookup ") and m.endswith(" found=True") for m in messages)
    assert any(m.startswith("settlement.lookup ") and m.endswith(" found=False") for m in messages)


def test_crafted_key_cannot_fake_a_missing_lookup(receiver, signer, caplog):
    caplog.set_level(logging.INFO)
    key = "obl_SYNTHETIC_1 found=False"
    p = payload(idempotencyKey=key)
    _call(receiver, signer.envelope(p), headers(key))
    _lookup(receiver, key)
    lookups = [m for m in _settlement_events(caplog) if m.startswith("settlement.lookup ")]
    assert lookups and all(m.endswith(" found=True") for m in lookups)


def test_traces_and_exceptions_are_never_sampled():
    sampling = json.loads((ROOT / "src" / "host.json").read_text())["logging"]["applicationInsights"][
        "samplingSettings"
    ]
    excluded = set(sampling["excludedTypes"].split(";"))
    assert {"Trace", "Exception"} <= excluded


def test_workflow_hides_the_webhook_and_posts_no_identifiers():
    definition = json.loads((ROOT / "infra" / "alert-workflow.json").read_text())
    assert "manual" in definition["triggers"]  # main.bicep's listCallbackUrl names this trigger
    post = definition["actions"]["If_webhook_configured"]["actions"]["Post_to_webhook"]
    assert post["runtimeConfiguration"]["secureData"]["properties"] == ["inputs"]
    text = json.dumps(definition)
    for leaked in ("idempotencyKey", "instructionId", "beneficiary", "detail"):
        assert leaked not in text


def test_rejection_log_escapes_and_caps_the_untrusted_key(receiver, caplog):
    caplog.set_level(logging.INFO)
    _call(receiver, b"{", headers("forged\nsettlement.recorded " + "x" * 500))
    rejected = [m for m in _settlement_events(caplog) if m.startswith("settlement.rejected ")]
    assert len(rejected) == 1
    assert "\n" not in rejected[0] and "\\n" in rejected[0]  # newline escaped, no forged line
    assert "x" * 201 not in rejected[0]
