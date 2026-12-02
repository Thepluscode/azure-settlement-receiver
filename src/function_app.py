"""Azure Settlement Receiver — Python v2 programming model.

GET  /api/health                         liveness, static synthetic data
POST /api/v1/settlement-instructions     ACN signed-request-v1 receiver (Phase 2)

The receiver verifies and records instructions; it executes nothing and moves
no money. Accepted instructions are answered with status HELD. Synthetic data
only. Not TrustLedger.

Auth level is anonymous on purpose: ACN's HTTP adapter sends no function key
(it rejects query strings and adds no auth header). Authenticity comes from the
Ed25519 signature checked against independently provisioned keys.
"""

import functools
import json
import logging
import os

import azure.functions as func

from evidence_store import EvidenceStore, InstructionConflict
from settlement_contract import Rejection, load_trusted_keys, verify_request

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
            "phase": 2,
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
        logging.warning(
            "settlement.rejected code=%s status=%s detail=%s",
            rejection.code,
            rejection.status,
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
