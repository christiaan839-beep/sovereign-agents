"""Customer messages: read what customers ask, stage replies from the owner's facts."""

from __future__ import annotations

from importlib.resources import files

from sovereign_agents.kit import Job, RunContext

from ...connectors.business import Business
from ..spec import JobSpec
from .apply import ReplyApplier
from .caps import FENCE, NAME, ReplyCaps
from .tools import build_tools

PROMPT = files(__name__).joinpath("prompt.md").read_text("utf-8")
TASK = "Go through the waiting customer messages now: stage a reply or report each one."


def build_job(ctx: RunContext, business: Business, caps: ReplyCaps | None = None) -> Job:
    return Job(
        name=NAME,
        system_prompt=f"{PROMPT.strip()}\n\n{FENCE.notice}",
        task_prompt=TASK,
        tools=build_tools(ctx, business, caps or ReplyCaps()),
        max_turns=40,
    )


SPEC = JobSpec(name=NAME, build=build_job, applier=ReplyApplier)

__all__ = ["FENCE", "NAME", "PROMPT", "SPEC", "TASK", "build_job"]
