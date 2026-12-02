"""Append-only evidence log in Azure Table Storage.

Each accepted instruction is written as two entities in one entity-group
transaction: one keyed by the idempotency key, one by the instruction ID.
The transaction is atomic, so either both exist or neither does, and a second
instruction can never reuse either key. Nothing is ever updated or deleted.

Row keys are SHA-256 hex of the original value: Table Storage forbids
characters such as / \\ # ? in keys, and a fixed-length hex key accepts any
idempotency key ACN can produce. The original values are stored as properties.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from typing import Any

from azure.core.exceptions import ResourceNotFoundError
from azure.data.tables import TableClient, TableServiceClient, TableTransactionError
from azure.identity import ManagedIdentityCredential

from settlement_contract import VerifiedInstruction

# ponytail: one partition. Azure's per-partition target is ~2,000 entities/s,
# far above a portfolio receiver; shard by a hash prefix if that ever matters.
PARTITION = "settlement-v1"
# HELD: received, verified and recorded; nothing executed. ACN keeps the case
# open on HELD and its reconcile job keeps polling. Never SETTLED: no money moves.
RECEIVED_STATUS = "HELD"


class InstructionConflict(Exception):
    """The idempotency key or instruction ID already belongs to a different request."""


def row_key(kind: str, value: str) -> str:
    return f"{kind}-{hashlib.sha256(value.encode()).hexdigest()}"


class EvidenceStore:
    def __init__(self, table: TableClient):
        self.table = table

    @classmethod
    def from_environment(cls) -> EvidenceStore:
        name = os.environ.get("EVIDENCE_TABLE_NAME", "evidence")
        connection = os.environ.get("EVIDENCE_TABLE_CONNECTION_STRING")
        if connection:
            # Local development (Azurite). In Azure the table is created by Bicep.
            service = TableServiceClient.from_connection_string(connection)
            return cls(service.create_table_if_not_exists(name))
        endpoint = os.environ.get("EVIDENCE_TABLE_ENDPOINT")
        client_id = os.environ.get("AZURE_CLIENT_ID")
        if not endpoint or not client_id:
            raise RuntimeError(
                "Set EVIDENCE_TABLE_CONNECTION_STRING (local) or "
                "EVIDENCE_TABLE_ENDPOINT and AZURE_CLIENT_ID (Azure)"
            )
        credential = ManagedIdentityCredential(client_id=client_id)
        return cls(TableClient(endpoint=endpoint, table_name=name, credential=credential))

    def record(self, instruction: VerifiedInstruction) -> tuple[dict[str, Any], bool]:
        """Store a verified instruction. Returns (response, created).

        A replay of the identical request returns the original response with
        created=False. Any other reuse of either key raises InstructionConflict.
        """
        payload = instruction.payload
        received_at = datetime.now(UTC).isoformat()
        response = {
            "status": RECEIVED_STATUS,
            "externalReference": f"asr_{uuid.uuid4().hex}",
            "requestHash": instruction.request_hash,
            "instructionId": payload["instructionId"],
            "idempotencyKey": payload["idempotencyKey"],
            "amount": payload["amount"],
            "beneficiary": payload["beneficiary"],
            "receivedAt": received_at,
            "execution": "none",
        }
        envelope = {
            "payload": payload,
            "signature": instruction.signature,
            "keyId": instruction.key_id,
            "hash": instruction.request_hash,
        }
        common = {
            "PartitionKey": PARTITION,
            "requestHash": instruction.request_hash,
            "instructionId": payload["instructionId"],
            "idempotencyKey": payload["idempotencyKey"],
            "envelope": json.dumps(envelope, sort_keys=True),
            "response": json.dumps(response, sort_keys=True),
            "receivedAt": received_at,
        }
        operations = [
            ("create", {**common, "RowKey": row_key("key", payload["idempotencyKey"]), "kind": "idempotency-key"}),
            ("create", {**common, "RowKey": row_key("id", payload["instructionId"]), "kind": "instruction-id"}),
        ]
        try:
            self.table.submit_transaction(operations)
        except TableTransactionError as exc:
            if exc.status_code != 409:
                raise
            return self._replay(instruction), False
        return response, True

    def _replay(self, instruction: VerifiedInstruction) -> dict[str, Any]:
        payload = instruction.payload
        try:
            existing = self.table.get_entity(PARTITION, row_key("key", payload["idempotencyKey"]))
        except ResourceNotFoundError:
            raise InstructionConflict(
                "instructionId already recorded under a different idempotency key"
            ) from None
        # requestHash covers every payload field, instructionId included.
        if existing["requestHash"] != instruction.request_hash:
            raise InstructionConflict("idempotencyKey already recorded for a different request")
        return json.loads(existing["response"])

    def get_by_idempotency_key(self, key: str) -> dict[str, Any] | None:
        """The stored original response for a key, or None. A point read."""
        try:
            entity = self.table.get_entity(PARTITION, row_key("key", key))
        except ResourceNotFoundError:
            return None
        return json.loads(entity["response"])
