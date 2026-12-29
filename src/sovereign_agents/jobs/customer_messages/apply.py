"""The host's side of a reply, run only after the owner's yes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sovereign_agents.kit import Change

from ...connectors.business import Business
from ...connectors.messages import OutgoingMessage
from .caps import CustomerReply, ReplyCaps, cap_violations, conversation_of


@dataclass(frozen=True)
class ReplyApplier:
    business: Business
    caps: ReplyCaps = field(default_factory=ReplyCaps)

    def cap_violations(self, change: Change) -> list[str]:
        """The caps in force now: the customer may have written again, or a fact changed."""
        return cap_violations(
            CustomerReply.from_payload(change.payload),
            self.caps,
            self.business.messages.waiting(),
            self.business.facts.approved(),
        )

    def apply(self, change: Change) -> dict[str, Any]:
        """Send the reply into the conversation it answers, and nowhere else."""
        reply = CustomerReply.from_payload(change.payload)
        conversation = conversation_of(reply.source_message_id, self.business.messages.waiting())
        if not conversation:
            # Answered between the cap check and here: nothing is sent a second time.
            raise LookupError(f"message {reply.source_message_id} no longer waits for an answer")
        reference = self.business.messages.send(
            OutgoingMessage(
                idempotency_key=change.idempotency_key,
                conversation_id=conversation[-1].conversation_id,
                body=reply.reply,
                in_reply_to=reply.source_message_id,
            )
        )
        return {"replyRef": reference}
