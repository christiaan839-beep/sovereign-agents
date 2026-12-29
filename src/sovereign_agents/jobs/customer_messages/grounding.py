"""Does a reply say only what the owner's facts say? The part of that code can check.

Every figure, number word and link in a reply must stand in a fact the reply cites, written the
same way. A figure keeps its currency sign or percent sign, so ``90 minutes`` does not cover
``R90``. Code cannot check the rest of the wording: the owner reads the reply beside its facts
before saying yes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_LINK = re.compile(
    r"\w+://\S+|(?:[^\s@<>()]+@)?(?:[\w-]+\.)+[^\W\d_]{2,}(?:[/?#]\S*)?", re.IGNORECASE
)
_FIGURE = re.compile(r"(?:(?<![^\W\d_])R|[$€£])?\s?\d+(?:[.,:]\d+)*\s?%?")
_NUMBER_WORD = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen"
    r"|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    r"|hundred|thousand|half|percent)\b",
    re.IGNORECASE,
)


def claims(text: str) -> set[str]:
    """The figures, number words and links in ``text``, each in one normal form."""
    found = set()

    def link(match: re.Match[str]) -> str:
        found.add(re.sub(r"^https?://", "", match.group(0).casefold()).rstrip(".,;:!?)/'\""))
        return " "

    rest = _LINK.sub(link, text)
    found |= {re.sub(r"\s", "", match) for match in _FIGURE.findall(rest)}
    found |= {match.casefold() for match in _NUMBER_WORD.findall(rest)}
    return found


def ungrounded(reply: str, facts: Iterable[str]) -> list[str]:
    """What the reply claims that none of the facts say, sorted."""
    return sorted(claims(reply) - {claim for fact in facts for claim in claims(fact)})
