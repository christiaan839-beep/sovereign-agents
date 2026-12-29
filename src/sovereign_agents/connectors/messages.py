"""The business's customer messages: what waits for an answer, and replies out.

A conversation id is the connector's own name for a customer's thread. It is never the
customer's phone number: ids reach the model, the ledger and the signed receipts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from sovereign_agents.kit import Clock

from .files import items, read_json, text, whole
from .outbox import Outbox


@dataclass(frozen=True)
class CustomerMessage:
    message_id: str
    conversation_id: str
    customer: str
    received_at: datetime
    body: str


@dataclass(frozen=True)
class OutgoingMessage:
    idempotency_key: str
    conversation_id: str
    body: str
    in_reply_to: str


class Messages(Protocol):
    def waiting(self) -> list[CustomerMessage]:
        """Every customer message the business has not answered yet, oldest first."""
        ...

    def send(self, message: OutgoingMessage) -> str: ...


class SampleMessages:
    """Reads ``messages.json``; sending writes to the outbox's ``messages.jsonl``.

    A sample message says how many minutes ago it came in, so the sample's messages are always
    recent. A reply in the outbox answers its message and every earlier one in that conversation.
    """

    def __init__(self, messages_path: Path, outbox_dir: Path, clock: Clock) -> None:
        self._path = messages_path
        self._clock = clock
        self.outbox = Outbox(outbox_dir / "messages.jsonl")

    def _all(self) -> list[CustomerMessage]:
        where = str(self._path)
        now = self._clock.now()
        messages = [
            CustomerMessage(
                message_id=text(row, "message_id", where),
                conversation_id=text(row, "conversation_id", where),
                customer=text(row, "customer", where),
                received_at=now - timedelta(minutes=whole(row, "minutes_ago", where)),
                body=text(row, "body", where),
            )
            for row in items(read_json(self._path), "messages", where)
        ]
        return sorted(messages, key=lambda message: message.received_at)

    def waiting(self) -> list[CustomerMessage]:
        messages = self._all()
        answered = {record["inReplyTo"] for record in self.outbox.records()}
        answered_to = {
            m.conversation_id: m.received_at for m in messages if m.message_id in answered
        }
        return [
            m
            for m in messages
            if m.conversation_id not in answered_to
            or m.received_at > answered_to[m.conversation_id]
        ]

    def send(self, message: OutgoingMessage) -> str:
        reference = f"reply-{message.idempotency_key[:12]}"
        self.outbox.append(
            {
                "reference": reference,
                "conversationId": message.conversation_id,
                "body": message.body,
                "inReplyTo": message.in_reply_to,
            },
            key=message.idempotency_key,
        )
        return reference
