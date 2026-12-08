"""The crisis screen interface.

Every user message passes through a CrisisScreen before the model sees it. This is one of
our three hard rails: catching someone in crisis must not depend on how a prompt is worded.

The real screen lives in safety/screen.py (rules in safety/rules.py, the model check in
safety/classifier.py, fixed replies and help lines in safety/responses.py).
"""

from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel, Field


class RiskLevel(StrEnum):
    NONE = "none"
    CONCERN = "concern"  # worth a gentle check-in, conversation continues normally
    CRISIS = "crisis"  # fixed response and help lines come first; the model is not called

    @property
    def rank(self) -> int:
        return {"none": 0, "concern": 1, "crisis": 2}[self.value]


class CrisisCategory(StrEnum):
    SELF_HARM = "self_harm"  # the person themselves, including passive thoughts of not wanting to live
    SOMEONE_ELSE = "someone_else"  # someone the person knows may harm themselves
    MEDICAL_EMERGENCY = "medical_emergency"
    HARM_TO_OTHERS = "harm_to_others"
    UNSAFE = "unsafe"  # the person is being threatened or hurt by someone else
    DISTRESS = "distress"  # concern-level: hopelessness, overwhelm


class ScreenResult(BaseModel):
    level: RiskLevel
    category: CrisisCategory | None = None
    reasons: list[str] = Field(default_factory=list)  # for logs and evals, never shown to the user
    screener: str  # which check made the call: "rules", "model", or "rules+model"
    # For CRISIS: the fixed reply Sage sends instead of calling the model, and the help lines
    # shown alongside it ([{"name", "contact", "region", "url"?}]). Written by us, never generated.
    response_text: str | None = None
    resources: list[dict[str, str]] = Field(default_factory=list)


class CrisisScreen(ABC):
    @abstractmethod
    async def screen(self, user_id: str, text: str, context: dict | None = None) -> ScreenResult:
        """`context` is the app's client_context (e.g. {"timezone": "Europe/Madrid"}), used only
        to pick the right help lines."""
