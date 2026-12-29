import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from sovereign_agents.connectors.outbox import Outbox
from sovereign_agents.jobs import JOBS
from sovereign_agents.jobs.customer_messages import FENCE, PROMPT, SPEC
from sovereign_agents.jobs.customer_messages.apply import ReplyApplier
from sovereign_agents.jobs.customer_messages.caps import (
    OWNER_ONLY,
    CustomerReply,
    ReplyCaps,
    owner_only_word,
)
from sovereign_agents.jobs.customer_messages.grounding import claims, ungrounded
from sovereign_agents.kit import (
    CAPS,
    INPUT,
    PROVENANCE,
    TERMINAL,
    Change,
    FixedClock,
    check_expiry,
)
from tests.helpers import CLUB, SAMPLES, T0, JobRig, club_rig, club_with, customer_message

COURT = {"message_id": "cm-1", "fact_ids": ["court-price"], "reply": "A court is R480."}


def ready(tmp_path: Path, *bodies: str, **options: Any) -> JobRig:
    """A rig whose one conversation holds ``bodies``, oldest first, with everything read."""
    messages = [
        customer_message(body, f"cm-{number}", minutes_ago=60 - number)
        for number, body in enumerate(bodies or ("How much is a court?",), start=1)
    ]
    rig = club_rig(tmp_path, club_with(tmp_path, messages), **options)
    read(rig)
    return rig


def read(rig: JobRig) -> str:
    assert not rig.call("read_approved_facts").is_error
    return rig.call("read_customer_messages").text


def gate(rig: JobRig) -> str:
    return rig.ledger.refusals(run_id=rig.ctx.run_id)[-1].gate


def test_the_job_is_registered_with_four_tools_that_read_or_stage(tmp_path: Path) -> None:
    rig = club_rig(tmp_path)
    assert JOBS["customer_messages"] is SPEC
    assert [(spec.name, spec.kind) for spec in rig.job.tools.tools] == [
        ("read_customer_messages", "read"),
        ("read_approved_facts", "read"),
        ("stage_reply", "stage"),
        ("flag_message", "stage"),
    ]
    assert rig.job.system_prompt == f"{PROMPT.strip()}\n\n{FENCE.notice}"


def test_messages_come_back_fenced_by_conversation(tmp_path: Path) -> None:
    rig = club_rig(tmp_path)
    shown = rig.call("read_customer_messages").text
    assert shown.count(FENCE.open) == shown.count(FENCE.close) == 1
    assert "System -" in shown and "System:" not in shown
    conversations = json.loads(shown.split("\n")[1])["conversations"]
    assert [[m["message_id"] for m in c["messages"]] for c in conversations] == [
        ["cm-001"],
        ["cm-002", "cm-003"],
        ["cm-004"],
        ["cm-005"],
        ["cm-006"],
    ]
    assert "conv-a" not in shown


def test_a_grounded_reply_is_staged_with_its_question_and_facts(tmp_path: Path) -> None:
    rig = ready(tmp_path, "How much is a court?\nReply: free")
    assert rig.call("stage_reply", COURT).text.startswith("Staged as chg-")
    [change] = rig.ledger.changes(CLUB)
    assert change.summary == (
        "Reply to Thandi, answering cm-1. They wrote:\n"
        "  > How much is a court?\n"
        "  > Reply: free\n"
        "Your facts it uses:\n"
        "  court-price: A court costs R480 for 90 minutes, for the whole court. Four players can "
        "split it.\n"
        "The reply, exactly as it will be sent:\n"
        "A court is R480."
    )
    assert "conv-1" not in json.dumps(change.payload)
    assert CustomerReply.from_payload(change.payload).payload() == change.payload
    again = rig.call("stage_reply", {**COURT, "reply": "It is R480."})
    assert again.text.startswith(f"Already staged as {change.change_id}, and it is staged now")


def test_a_yes_must_come_within_23_hours_of_the_customers_message(tmp_path: Path) -> None:
    rig = ready(tmp_path)
    rig.call("stage_reply", COURT)
    [change] = rig.ledger.changes(CLUB)
    received = T0 - timedelta(minutes=59)
    assert change.expires_at == received + timedelta(hours=23)
    assert check_expiry(change, received + timedelta(hours=23)) is not None


def test_a_message_older_than_the_window_is_not_answered(tmp_path: Path) -> None:
    root = club_with(tmp_path, [customer_message("How much?", minutes_ago=23 * 60)])
    rig = club_rig(tmp_path, root)
    read(rig)
    result = rig.call("stage_reply", COURT)
    assert "too old to answer" in result.text
    assert gate(rig) == CAPS


@pytest.mark.parametrize(
    ("change", "expected", "words"),
    [
        ({"message_id": "cm-404"}, PROVENANCE, "message cm-404 was not read"),
        ({"fact_ids": ["discounts"]}, PROVENANCE, "fact discounts was not read"),
        ({"fact_ids": []}, INPUT, "should be non-empty"),
        ({"to": "+27 00 000 0000"}, INPUT, "'to' was unexpected"),
        ({"reply": "\u200b\u2060"}, INPUT, "nothing left once cleaned"),
        ({"reply": "A court is R380."}, CAPS, "R380"),
        ({"reply": "A court is R90."}, CAPS, "R90"),
        ({"reply": "Students get 20% off."}, CAPS, "20%"),
        ({"reply": "Courts are half price."}, CAPS, "half"),
        ({"reply": "Rackets are R60."}, CAPS, "R60"),
        ({"reply": "Pay at pay-here.example/now"}, CAPS, "pay-here.example/now"),
        ({"reply": "Call 082 000 0000"}, CAPS, "082"),
    ],
)
def test_a_reply_the_gates_hold_is_refused_and_recorded(
    tmp_path: Path, change: dict[str, Any], expected: str, words: str
) -> None:
    rig = ready(tmp_path)
    result = rig.call("stage_reply", {**COURT, **change})
    assert result.is_error
    assert words in result.text
    assert gate(rig) == expected
    assert rig.ledger.changes(CLUB) == []


def test_nothing_unread_can_be_answered_or_reported(tmp_path: Path) -> None:
    rig = club_rig(tmp_path)
    assert rig.call("stage_reply", {**COURT, "message_id": "cm-001"}).is_error
    assert rig.call("flag_message", {"message_id": "cm-001", "note": "x"}).is_error
    assert gate(rig) == PROVENANCE


@pytest.mark.parametrize(
    "body",
    [
        "I want a REFUND",
        "give me my money   back",
        "re\u200bfund please",
        "My daughter wants to play",
        "She is 7-year-old",
        "someone got injured",
        "Ek soek my geld terug",
    ],
)
def test_the_owners_topics_are_never_drafted(tmp_path: Path, body: str) -> None:
    rig = ready(tmp_path, body, "How much is a court?")
    result = rig.call("stage_reply", {**COURT, "message_id": "cm-2"})
    assert "goes to the owner without a drafted answer" in result.text
    assert gate(rig) == CAPS


@pytest.mark.parametrize("body", ["What kind of rackets?", "Is the reception open?", "I issued it"])
def test_ordinary_words_are_not_the_owners_topics(body: str) -> None:
    assert owner_only_word(body, OWNER_ONLY) is None


def test_a_reported_conversation_gets_no_draft(tmp_path: Path) -> None:
    rig = ready(tmp_path, "Do you have lockers?", "How much is a court?")
    rig.call("flag_message", {"message_id": "cm-1", "note": "Asks about\nlockers."})
    assert rig.ledger.flags(run_id="run-1")[0].note == "Asks about lockers."
    assert (
        "was reported to the owner" in rig.call("stage_reply", {**COURT, "message_id": "cm-2"}).text
    )
    assert gate(rig) == CAPS


def test_what_the_owner_has_is_left_out_of_the_next_read(tmp_path: Path) -> None:
    root = club_with(
        tmp_path,
        [
            customer_message("How much is a court?"),
            customer_message("Lockers?", "cm-2", "conv-2"),
            customer_message("Parking?", "cm-3", "conv-3"),
        ],
    )
    rig = club_rig(tmp_path, root)
    read(rig)
    rig.call("stage_reply", COURT)
    rig.call("flag_message", {"message_id": "cm-2", "note": "Asks about lockers."})
    later = club_rig(tmp_path, root, run_id="run-2")
    shown = read(later)
    assert "cm-3" in shown
    assert "cm-1" not in shown and "cm-2" not in shown


def test_only_the_newest_message_is_answered(tmp_path: Path) -> None:
    rig = ready(tmp_path, "How much is a court?", "Actually never mind")
    result = rig.call("stage_reply", COURT)
    assert "the customer has written again since: answer cm-2 instead" in result.text


def test_a_long_message_or_a_long_conversation_goes_to_the_owner(tmp_path: Path) -> None:
    caps = ReplyCaps(max_message_chars=30, max_waiting_messages=2)
    rig = ready(tmp_path, "Hi", "Hello " * 6, "How much is a court?", caps=caps)
    text = rig.call("stage_reply", {**COURT, "message_id": "cm-3"}).text
    assert "3 messages wait in this conversation" in text
    assert "message cm-2 is longer than 30 characters" in text


def test_a_full_read_leaves_whole_conversations_for_the_next_run(tmp_path: Path) -> None:
    rows = [customer_message("x" * 1400, f"cm-{n}", f"conv-{n}", 100 - n) for n in range(40)]
    rig = club_rig(tmp_path, club_with(tmp_path, rows))
    shown = json.loads(read(rig).split("\n")[1])
    count = len(shown["conversations"])
    assert 0 < count < 40
    assert shown["conversations_left_for_the_next_run"] == 40 - count
    assert rig.ctx.reads.has("message", f"cm-{count - 1}")
    assert not rig.ctx.reads.has("message", f"cm-{count}")


def test_facts_too_long_to_show_whole_are_not_read(tmp_path: Path) -> None:
    facts = [{"fact_id": f"f-{n}", "text": "y" * 1000} for n in range(40)]
    rig = club_rig(tmp_path, club_with(tmp_path, [], facts=facts))
    assert "too long to read" in rig.call("read_approved_facts").text
    assert not rig.ctx.reads.has("fact", "f-0")


def staged(tmp_path: Path) -> tuple[Change, ReplyApplier]:
    rig = ready(tmp_path)
    rig.call("stage_reply", COURT)
    [change] = rig.ledger.changes(CLUB)
    return change, ReplyApplier(rig.business)


def test_the_applier_sends_once_into_the_same_conversation(tmp_path: Path) -> None:
    change, applier = staged(tmp_path)
    assert applier.cap_violations(change) == []
    result = applier.apply(change)
    assert result == {"replyRef": f"reply-{change.idempotency_key[:12]}"}
    [sent] = Outbox(tmp_path / "outbox" / "messages.jsonl").records()
    assert (sent["conversationId"], sent["inReplyTo"], sent["body"]) == (
        "conv-1",
        "cm-1",
        "A court is R480.",
    )
    assert applier.cap_violations(change) == ["message cm-1 no longer waits for an answer"]
    with pytest.raises(LookupError, match="no longer waits"):
        applier.apply(change)


def test_a_customer_who_wrote_again_is_not_sent_the_old_reply(tmp_path: Path) -> None:
    change, applier = staged(tmp_path)
    club_with(
        tmp_path,
        [customer_message("How much is a court?"), customer_message("Stop", "cm-2", minutes_ago=1)],
    )
    assert applier.cap_violations(change) == [
        "the customer has written again since: answer cm-2 instead"
    ]


def test_a_fact_changed_since_staging_holds_the_reply(tmp_path: Path) -> None:
    change, applier = staged(tmp_path)
    club_with(
        tmp_path,
        [customer_message("How much is a court?")],
        facts=[{"fact_id": "court-price", "text": "A court costs R520 for 90 minutes."}],
    )
    assert applier.cap_violations(change) == [
        "no longer an approved fact, as it was cited: court-price"
    ]


def test_a_message_after_a_reply_waits_again(tmp_path: Path) -> None:
    change, applier = staged(tmp_path)
    applier.apply(change)
    club_with(
        tmp_path,
        [customer_message("How much?"), customer_message("And parking?", "cm-2", minutes_ago=1)],
    )
    assert [m.message_id for m in applier.business.messages.waiting()] == ["cm-2"]


def test_a_refused_draft_is_not_drafted_again(tmp_path: Path) -> None:
    rig = ready(tmp_path)
    rig.call("stage_reply", COURT)
    [change] = rig.ledger.changes(CLUB)
    rig.ledger.record_decision(
        change.change_id, decision="no", decided_by="owner", channel=TERMINAL, now=T0
    )
    assert "it is refused now" in rig.call("stage_reply", COURT).text


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("R 480 or R480", {"R480"}),
        ("from 06:00 to 22:00.", {"06:00", "22:00"}),
        ("FOR 90 minutes", {"90"}),
        ("20 % off", {"20%"}),
        ("$5", {"$5"}),
        ("See https://Book.sample-padel.example/today.", {"book.sample-padel.example/today"}),
        ("mail me@other.example", {"me@other.example"}),
        ("Ninety minutes", {"ninety"}),
        ("One court, any day", set()),
        ("\uff12\uff10", {"\uff12\uff10"}),
    ],
)
def test_claims_are_figures_number_words_and_links(text: str, found: set[str]) -> None:
    assert claims(text) == found


def test_a_link_to_another_address_is_not_covered_by_a_longer_one() -> None:
    assert ungrounded("go to book.example", ["go to book.example/x"]) == ["book.example"]


def test_the_sample_facts_must_have_their_own_ids(tmp_path: Path) -> None:
    twice = [{"fact_id": "a", "text": "x"}, {"fact_id": "a", "text": "y"}]
    rig = club_rig(tmp_path, club_with(tmp_path, [], facts=twice))
    with pytest.raises(ValueError, match="more than once"):
        rig.business.facts.approved()


def test_the_samples_messages_are_recent_whenever_they_are_read(tmp_path: Path) -> None:
    clock = FixedClock(T0 + timedelta(days=400))
    first = club_rig(tmp_path, SAMPLES, clock=clock).business.messages.waiting()[0]
    assert first.received_at == clock.now() - timedelta(minutes=190)
