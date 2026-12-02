"""Azure Settlement Receiver — Phase 1 placeholder (Python v2 model).

A single anonymous health endpoint so the deployed function app has
something to answer. It implements NO part of the settlement-instruction
contract (that is Phase 2): no header checks, no signature verification,
no idempotency, no storage writes. It returns static, synthetic data only.
"""

import json
import logging

import azure.functions as func

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Health check requested.")
    body = {
        "status": "ok",
        "service": "azure-settlement-receiver",
        "phase": 1,
        "contract": "not-implemented",
    }
    return func.HttpResponse(
        json.dumps(body),
        status_code=200,
        mimetype="application/json",
    )
