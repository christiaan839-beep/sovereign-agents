"""The job's tools: two that read and two that stage. None of them sends."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sovereign_agents.kit import (
    CAPS,
    INPUT,
    Refusal,
    RunContext,
    ToolResult,
    ToolSet,
    ToolSpec,
    check_caps,
    check_read,
    iso,
    sanitize_label,
)

from ...connectors.business import Business
from ...connectors.messages import CustomerMessage
from .caps import (
    FENCE,
    MAX_FACTS,
    MAX_ID_CHARS,
    MAX_REPLY_CHARS,
    NAME,
    CustomerReply,
    ReplyCaps,
    cap_violations,
    conversation_of,
    idempotency_key,
)

MAX_NOTE_CHARS = 500
MAX_NAME_CHARS = 60
# One read shows whole conversations up to about this many characters; the rest wait for the
# next run. The fence's own limit is higher, so nothing counted as read was cut away.
MAX_READ_CHARS = 30_000
MAX_FENCED = 100_000

NO_INPUT: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}

STAGE_REPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "message_id": {
            "type": "string",
            "maxLength": MAX_ID_CHARS,
            "description": "The message_id of the newest message in the conversation.",
        },
        "fact_ids": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_FACTS,
            "uniqueItems": True,
            "items": {"type": "string", "maxLength": MAX_ID_CHARS},
            "description": "The fact_id of every approved fact the reply uses.",
        },
        "reply": {
            "type": "string",
            "minLength": 1,
            "maxLength": MAX_REPLY_CHARS,
            "description": "The reply, exactly as the customer would get it.",
        },
    },
    "required": ["message_id", "fact_ids", "reply"],
    "additionalProperties": False,
}

FLAG_MESSAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "message_id": {"type": "string", "description": "The message_id of the message."},
        "note": {
            "type": "string",
            "minLength": 1,
            "maxLength": MAX_NOTE_CHARS,
            "description": "What the customer needs and why it is the owner's to answer.",
        },
    },
    "required": ["message_id", "note"],
    "additionalProperties": False,
}


def _name(message: CustomerMessage) -> str:
    return sanitize_label(FENCE.sanitize_text(message.customer), MAX_NAME_CHARS) or "a customer"


def _quoted(message: CustomerMessage) -> list[str]:
    """The customer's words for the owner, each line marked, so none passes for the kit's own."""
    return [f"  > {line}" for line in FENCE.sanitize_text(message.body).splitlines()]


def _by_conversation(waiting: list[CustomerMessage]) -> list[list[CustomerMessage]]:
    grouped: dict[str, list[CustomerMessage]] = {}
    for message in waiting:
        grouped.setdefault(message.conversation_id, []).append(message)
    return list(grouped.values())


def build_tools(ctx: RunContext, business: Business, caps: ReplyCaps) -> ToolSet:
    def reported() -> set[str]:
        """Messages reported in this run, or before it and not yet shown to the owner."""
        flags = ctx.ledger.flags(run_id=ctx.run_id) + ctx.ledger.open_flags(ctx.business)
        return {flag.source_id for flag in flags}

    async def read_customer_messages(arguments: dict[str, Any]) -> ToolResult:
        done = reported()
        staged = {change.idempotency_key for change in ctx.ledger.changes(ctx.business)}
        shown: list[dict[str, Any]] = []
        size = not_shown = 0
        for conversation in _by_conversation(business.messages.waiting()):
            newest = conversation[-1].message_id
            if newest in done or idempotency_key(ctx.business, newest) in staged:
                continue  # the owner has it already
            messages = conversation[-caps.max_waiting_messages :]
            entry = {
                "customer": _name(conversation[-1]),
                "messages": [
                    {
                        "message_id": m.message_id,
                        "received_at": iso(m.received_at),
                        "body": FENCE.sanitize_text(m.body, caps.max_message_chars),
                    }
                    for m in messages
                ],
            }
            length = len(json.dumps(entry, ensure_ascii=False))
            if not_shown or (shown and size + length > MAX_READ_CHARS):
                not_shown += 1
                continue
            shown.append(entry)
            size += length
            ctx.reads.add("message", [m.message_id for m in messages])
        payload = {"conversations": shown, "conversations_left_for_the_next_run": not_shown}
        return ToolResult(FENCE.fence_payload(payload, MAX_FENCED))

    async def read_approved_facts(arguments: dict[str, Any]) -> ToolResult:
        facts = business.facts.approved()
        rows = [{"fact_id": fact.fact_id, "text": fact.text} for fact in facts]
        if len(json.dumps(rows, ensure_ascii=False)) > MAX_READ_CHARS:
            return ctx.refused(
                "read_approved_facts",
                Refusal(INPUT, "the approved facts are too long to read; report every message"),
            )
        ctx.reads.add("fact", [fact.fact_id for fact in facts])
        return ToolResult(FENCE.fence_payload({"facts": rows}, MAX_FENCED))

    async def stage_reply(arguments: dict[str, Any]) -> ToolResult:
        message_id = str(arguments["message_id"])
        fact_ids = [str(fact_id) for fact_id in arguments["fact_ids"]]
        refusal = check_read(ctx.reads, "message", [message_id]) or check_read(
            ctx.reads, "fact", fact_ids
        )
        if refusal is not None:
            return ctx.refused("stage_reply", refusal)
        # The reply is cleaned once, here, and that text is checked, stored, shown to the owner
        # whole and sent: what the owner approves is what the customer gets.
        text = FENCE.sanitize_text(str(arguments["reply"]), MAX_REPLY_CHARS).strip()
        if not text:
            return ctx.refused("stage_reply", Refusal(INPUT, "reply has nothing left once cleaned"))
        waiting = business.messages.waiting()
        approved = business.facts.approved()
        reply = CustomerReply(
            source_message_id=message_id,
            facts=tuple(fact for fact in approved if fact.fact_id in fact_ids),
            reply=text,
        )
        refusal = check_caps(cap_violations(reply, caps, waiting, approved))
        if refusal is not None:
            return ctx.refused("stage_reply", refusal)
        conversation = conversation_of(message_id, waiting)
        if reported() & {m.message_id for m in conversation}:
            return ctx.refused(
                "stage_reply",
                Refusal(CAPS, "this conversation was reported to the owner, who answers it"),
            )
        message = conversation[-1]
        now = ctx.clock.now()
        time_left = min(message.received_at + caps.reply_window - now, caps.reply_window)
        if time_left <= timedelta(0):
            return ctx.refused(
                "stage_reply",
                Refusal(CAPS, f"message {message_id} is too old to answer; report it"),
            )
        summary = [
            f"Reply to {_name(message)}, answering {message_id}. They wrote:",
            *(line for m in conversation for line in _quoted(m)),
            "Your facts it uses:",
            *(f"  {fact.fact_id}: {sanitize_label(fact.text, 400)}" for fact in reply.facts),
            "The reply, exactly as it will be sent:",
            reply.reply,
        ]
        change, created = ctx.ledger.stage_change(
            run_id=ctx.run_id,
            business=ctx.business,
            job=NAME,
            kind="customer_reply",
            idempotency_key=idempotency_key(ctx.business, message_id),
            payload=reply.payload(),
            summary="\n".join(summary),
            now=now,
            ttl=time_left,
        )
        if not created:
            return ToolResult(
                f"Already staged as {change.change_id}, and it is {change.status} now; "
                "nothing new was staged."
            )
        return ToolResult(
            f"Staged as {change.change_id}. It waits for the owner's yes until "
            f"{iso(change.expires_at)}; nothing is sent until then."
        )

    async def flag_message(arguments: dict[str, Any]) -> ToolResult:
        message_id = str(arguments["message_id"])
        refusal = check_read(ctx.reads, "message", [message_id])
        if refusal is not None:
            return ctx.refused("flag_message", refusal)
        flag = ctx.ledger.add_flag(
            run_id=ctx.run_id,
            business=ctx.business,
            source_id=message_id,
            note=sanitize_label(arguments["note"], MAX_NOTE_CHARS),
            now=ctx.clock.now(),
        )
        return ToolResult(f"Reported to the owner as {flag.flag_id}. Nothing else happens.")

    return ToolSet(
        NAME,
        (
            ToolSpec(
                "read_customer_messages",
                "Read the customer messages that wait for an answer, by conversation, oldest "
                "first. Conversations already staged or reported are left out.",
                NO_INPUT,
                "read",
                read_customer_messages,
            ),
            ToolSpec(
                "read_approved_facts",
                "Read the facts the owner has approved for replies: each fact_id and its text.",
                NO_INPUT,
                "read",
                read_approved_facts,
            ),
            ToolSpec(
                "stage_reply",
                "Stage one reply to the newest message of a conversation, citing the approved "
                "facts it uses. Staging only records it for the owner's yes; it sends nothing. "
                "A figure or link that no cited fact holds is refused.",
                STAGE_REPLY_SCHEMA,
                "stage",
                stage_reply,
            ),
            ToolSpec(
                "flag_message",
                "Report a message to the owner, who answers it: one the facts do not cover, one "
                "that is the owner's to answer, or one you do not trust. It changes nothing else.",
                FLAG_MESSAGE_SCHEMA,
                "stage",
                flag_message,
            ),
        ),
        on_refusal=ctx.record_refusal,
    )
