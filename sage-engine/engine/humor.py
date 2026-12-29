"""Sage's joke drawer: when a joke may be offered, and which ones.

Humor is part of Sage's character, but a joke in the wrong moment does real harm in a health
conversation. So the decision is split:

- The brain (this module) decides whether the language layer is offered any jokes at all, and
  refuses on anything that looks heavy. This part is deterministic and tested.
- The language layer decides whether one of the offered jokes actually fits, guided by the
  persona ("Humor" in persona/sage.md). Offered never means required.

A joke from the drawer is offered at most once per conversation, and never one already told
in the history Sage can see. Jokes Sage makes up in the moment (a wry aside about the
person's own situation) are governed by the persona alone.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

from engine.types import ChatMessage
from safety.crisis import RiskLevel, ScreenResult
from safety.rules import is_sensitive

JOKES_PATH = Path(__file__).resolve().parent.parent / "persona" / "jokes.txt"

# Words that mean "not now". Deliberately broad: a missed joke costs nothing, a joke told to
# someone who is frightened, grieving or hurting costs trust.
HEAVY = re.compile(
    r"\b("
    r"bloodwork|blood work|lab results?|test results?|results|scan|scans|mri|x-?ray|numbers|levels|"
    r"doctor wants|specialist|worr\w*|nervous|sick|ill|illness|symptom\w*|flare\w*|dizz\w*|faint\w*|"
    r"cancer|tumou?r|biops\w*|diagnos\w*|chemo\w*|radiation|stroke|heart attack|surgery|hospital\w*|"
    r"emergency|\ber\b|icu|hospice|terminal|relapse\w*|miscarr\w*|overdos\w*|"
    r"died|dying|death|dead|passed away|funeral|grie\w*|mourn\w*|lost (my|our|his|her|their)|"
    r"scared|terrified|afraid|frighten\w*|panic\w*|anxi\w*|depress\w*|hopeless|lonely|alone|"
    r"crying|cried|in tears|overwhelm\w*|burn(ed|t)? out|burnout|exhausted|can't cope|cannot cope|"
    r"pain|hurts?|hurting|ache\w*|agony|bleed\w*|"
    r"abus\w*|assault\w*|trauma\w*|divorce\w*|evict\w*|laid off|fired|"
    r"can't afford|cannot afford|denied|denial|debt|bill|bills"
    r")\b",
    re.IGNORECASE,
)

STOPWORDS = frozenset(
    "about after again also always been before being both could does doing down each every from "
    "have having here into just know like made make many more most much need only other over "
    "really said same should some such than that their them then there these they thing think "
    "this those through today very want well were what when where which while will with would "
    "your yours joke jokes".split()
)


@lru_cache(maxsize=4)
def load_jokes(path: Path = JOKES_PATH) -> tuple[str, ...]:
    if not path.exists():
        return ()
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOPWORDS}


def _told(joke: str, history: list[ChatMessage]) -> bool:
    key = joke[:40].lower()
    return any(m.role == "assistant" and m.text and key in m.text.lower() for m in history)


def may_offer(message: str, screen: ScreenResult | None, history: list[ChatMessage], jokes: tuple[str, ...]) -> bool:
    """True only when nothing suggests this is a hard moment and no drawer joke has been told
    yet in this conversation."""
    if not jokes:
        return False
    if screen is not None and screen.level != RiskLevel.NONE:
        return False
    recent = [message] + [m.text for m in history[-4:] if m.role == "user" and m.text]
    if any(is_sensitive(t) or HEAVY.search(t) for t in recent):
        return False
    return not any(_told(j, history) for j in jokes)


def pick(
    message: str, history: list[ChatMessage], seed: str, jokes: tuple[str, ...] | None = None, n: int = 3
) -> list[str]:
    """A few candidates: jokes that share a word with the message first, then a stable shuffle,
    so the same turn always offers the same jokes and different conversations get variety."""
    jokes = load_jokes() if jokes is None else jokes
    words = _stems(message)

    def order(joke: str) -> tuple[int, str]:
        overlap = len(words & _stems(joke))
        return (-overlap, hashlib.sha256(f"{seed}|{joke}".encode()).hexdigest())

    return sorted(jokes, key=order)[:n]


def section(candidates: list[str]) -> str:
    return (
        "## Joke drawer (optional)\n"
        "A few groaners on hand in case this moment is light. Using one is never required, and "
        "most replies should not have one. Use at most one, only if it fits the Humor rules in "
        "your persona and the person seems up for it; otherwise ignore this section completely. "
        "Never mention the drawer.\n" + "\n".join(f"- {j}" for j in candidates)
    )


def drawer_for_turn(
    message: str,
    screen: ScreenResult | None,
    history: list[ChatMessage],
    seed: str,
    jokes: tuple[str, ...] | None = None,
) -> str | None:
    """The prompt section for this turn, or None when no joke should be offered."""
    jokes = load_jokes() if jokes is None else jokes
    if not may_offer(message, screen, history, jokes):
        return None
    return section(pick(message, history, seed, jokes))


FIRST_MESSAGE_NOTE = (
    "## Where this conversation is\n"
    "This is the person's first message in a new conversation. Greet them like someone you're "
    "glad to see, not like a new ticket. If the recent conversations above left something open "
    "(an appointment, a goal, something they were going to try, a worry), and their message "
    "leaves room for it, ask how it went in one natural line. If their message is urgent or "
    "heavy, deal with that first and save the catch-up."
)


def is_first_message(history: list[ChatMessage]) -> bool:
    return not any(m.role == "assistant" for m in history)
