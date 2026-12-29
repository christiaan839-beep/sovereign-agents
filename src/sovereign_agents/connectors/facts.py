"""What the owner has approved the business to say about itself."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .files import items, read_json, text


@dataclass(frozen=True)
class Fact:
    fact_id: str
    text: str


class Facts(Protocol):
    def approved(self) -> list[Fact]: ...


class SampleFacts:
    """Reads ``facts.json``."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def approved(self) -> list[Fact]:
        where = str(self._path)
        facts = [
            Fact(text(row, "fact_id", where), text(row, "text", where))
            for row in items(read_json(self._path), "facts", where)
        ]
        if len({fact.fact_id for fact in facts}) != len(facts):
            raise ValueError(f"{where}: a fact_id appears more than once")
        return facts
