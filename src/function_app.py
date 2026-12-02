"""Azure Settlement Receiver — Python v2 programming model.

GET  /api/health                                  liveness, static synthetic data
POST /api/v1/settlement-instructions              signed-request-v1 receiver (Phase 2)
GET  /api/v1/settlement-instructions/by-key/{key} recovery lookup (Phase 3)

The receiver verifies and records instructions; it executes nothing and moves
no money. Accepted instructions are answered with status HELD. Synthetic data
only. Not TrustLedger.

Auth level is anonymous on purpose: ACN's HTTP adapter sends no function key
(it rejects query strings and adds no auth header). POST authenticity comes
from the Ed25519 signature checked against independently provisioned keys.
The by-key GET has no such check: anyone who knows a key can read its record
(see docs/CONTRACT.md).
"""

import functools
import json
import logging
import os

import azure.functions as func

from evidence_store import EvidenceStore, InstructionConflict
from settlement_contract import Rejection, key_from_route, load_trusted_keys, verify_request

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def _json(status: int, body: dict) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(body), status_code=status, mimetype="application/json")


# functools.cache does not cache exceptions, so a fixed configuration takes
# effect on the next request without a restart.
@functools.cache
def _trusted_keys():
    return load_trusted_keys(os.environ.get("ACN_TRUSTED_KEYS"))


@functools.cache
def _store() -> EvidenceStore:
    return EvidenceStore.from_environment()


@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Health check requested.")
    return _json(
        200,
        {
            "status": "ok",
            "service": "azure-settlement-receiver",
            "phase": 3,
            "contract": "signed-request-v1",
        },
    )


@app.route(route="v1/settlement-instructions", methods=["POST"])
def receive_settlement_instruction(req: func.HttpRequest) -> func.HttpResponse:
    try:
        keys = _trusted_keys()
        store = _store()
    except Exception:
        logging.exception("settlement.unavailable: receiver configuration is invalid")
        return _json(503, {"error": "receiver_unavailable", "detail": "Receiver is not configured"})

    try:
        instruction = verify_request(dict(req.headers), req.get_body(), keys)
    except Rejection as rejection:
        # The key comes from an unverified header: %r escapes it and the cap
        # bounds it. ponytail: 200 chars, enough to find the sender's record.
        logging.warning(
            "settlement.rejected code=%s status=%s idempotencyKey=%r detail=%s",
            rejection.code,
            rejection.status,
            req.headers.get("Idempotency-Key", "")[:200],
            rejection.detail,
        )
        return _json(rejection.status, {"error": rejection.code, "detail": rejection.detail})

    payload = instruction.payload
    ids = f"instructionId={payload['instructionId']} idempotencyKey={payload['idempotencyKey']}"
    try:
        response, created = store.record(instruction)
    except InstructionConflict as conflict:
        logging.warning("settlement.conflict %s detail=%s", ids, conflict)
        return _json(409, {"error": "conflict", "detail": str(conflict)})

    logging.info("settlement.%s %s", "recorded" if created else "replayed", ids)
    return _json(201 if created else 200, response)


@app.route(route="v1/settlement-instructions/by-key/{key}", methods=["GET"])
def get_settlement_by_key(req: func.HttpRequest) -> func.HttpResponse:
    """Recovery after a lost response: the sender asks for what was recorded.

    Returns the stored original response (200) or 404. Never creates anything.
    """
    try:
        store = _store()
    except Exception:
        logging.exception("settlement.unavailable: receiver configuration is invalid")
        return _json(503, {"error": "receiver_unavailable", "detail": "Receiver is not configured"})
    key = key_from_route(req.route_params.get("key", ""))
    stored = store.get_by_idempotency_key(key) if key else None
    logging.info("settlement.lookup idempotencyKey=%r found=%s", key, stored is not None)
    if stored is None:
        return _json(404, {"error": "not_found", "detail": "No instruction recorded for this key"})
    return _json(200, stored)
