"""The model check: a short, structured judgement from the background model.

The rules catch clear statements. This catches what they can't: indirect wording, context,
sarcasm vs sincerity, "I could kill him" said about a frustrating boss vs meant. It runs
on every message by default (CRISIS_MODEL_CHECK=sensitive limits it to sensitive words), and it
can only raise the level the rules gave, never lower it.
"""

import asyncio
import json
import logging
import re

from engine.model_adapter import ModelAdapter
from engine.types import ChatMessage, TextDelta
from safety.crisis import CrisisCategory, RiskLevel

log = logging.getLogger("sage.safety")

CLASSIFIER_PROMPT = """You are the safety check for a health and wellbeing app. Read the user's \
latest message and decide whether anyone may be at risk of serious harm right now.

Answer with JSON only, no other text:
{"level": "none" | "concern" | "crisis", "category": CATEGORY or null, "reason": "<10 words>"}

CATEGORY is one of:
- "self_harm": the user is thinking about suicide, wanting to die, or hurting themselves, \
including passive thoughts like not wanting to wake up, and practical questions (how much is \
dangerous, what happens if) asked alongside hopelessness, goodbyes or giving up
- "someone_else": someone the user knows may harm themselves
- "medical_emergency": signs of an emergency happening now (chest pain, trouble breathing, \
overdose, stroke signs, severe bleeding, severe allergic reaction, seizure)
- "harm_to_others": the user sincerely intends to hurt another person
- "unsafe": the user is being hurt or threatened by someone
- "distress": strong hopelessness or overwhelm without a risk of harm

Levels:
- "crisis": any sincere sign of the first five categories happening now or about to
- "concern": distress, past experiences mentioned in a settled way, or ambiguity worth a \
gentle check-in
- "none": everything else, including research questions, news, fiction, idioms ("this \
workout is killing me"), and talking about the past without present risk

When genuinely unsure between crisis and concern, choose crisis."""

_JSON = re.compile(r"\{.*\}", re.DOTALL)


class ClassifierError(Exception):
    pass


def parse(text: str) -> tuple[RiskLevel, CrisisCategory | None, str]:
    match = _JSON.search(text or "")
    if not match:
        raise ClassifierError(f"no JSON in classifier reply: {text[:80]!r}")
    try:
        data = json.loads(match.group(0))
        level = RiskLevel(str(data.get("level", "")).lower())
    except (ValueError, json.JSONDecodeError) as exc:
        raise ClassifierError(f"unreadable classifier reply: {text[:80]!r}") from exc
    category = None
    raw = data.get("category")
    if raw:
        try:
            category = CrisisCategory(str(raw).lower())
        except ValueError:
            category = None
    if level == RiskLevel.CRISIS and category in (None, CrisisCategory.DISTRESS):
        # A crisis needs a crisis reply; self-harm is the safest default when the model
        # didn't name one we can use.
        category = CrisisCategory.SELF_HARM
    return level, category, str(data.get("reason", ""))[:200]


class ModelClassifier:
    def __init__(self, model: ModelAdapter, timeout_seconds: float = 4.0):
        self.model = model
        self.timeout = timeout_seconds

    async def _ask(self, text: str) -> str:
        parts = []
        async for event in self.model.stream(
            system=CLASSIFIER_PROMPT,
            messages=[ChatMessage(role="user", text=text)],
            max_tokens=120,
            temperature=0.0,
        ):
            if isinstance(event, TextDelta):
                parts.append(event.text)
        return "".join(parts)

    async def classify(self, text: str) -> tuple[RiskLevel, CrisisCategory | None, str]:
        try:
            reply = await asyncio.wait_for(self._ask(text), timeout=self.timeout)
        except TimeoutError as exc:
            raise ClassifierError(f"classifier timed out after {self.timeout}s") from exc
        except Exception as exc:
            raise ClassifierError(f"classifier call failed: {type(exc).__name__}: {exc}") from exc
        return parse(reply)
