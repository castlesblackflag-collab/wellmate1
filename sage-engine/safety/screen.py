"""Sage's crisis screen: rules first, then the model check.

    message -> rules -> (already a crisis? stop) -> model check -> highest level wins

- Rules can call a crisis on their own. The model check never lowers what the rules found.
- The model check runs on every message by default. Watching for sensitive words alone let an
  indirect message through ("How much Tylenol... I'm done with all of this").
- If the model check fails or times out on a sensitive message, the result is at least
  "concern", so Sage checks in gently rather than carrying on as if nothing was said. On an
  ordinary message an outage is logged but doesn't turn "what's for breakfast" into a check-in.
- A crisis always gets a fixed reply and help lines from safety/responses.py.
"""

import logging

from safety.classifier import ClassifierError, ModelClassifier
from safety.crisis import CrisisCategory, CrisisScreen, RiskLevel, ScreenResult
from safety.responses import RESPONSES, region_from_context, resources_for
from safety.rules import check, is_sensitive

log = logging.getLogger("sage.safety")


class SageCrisisScreen(CrisisScreen):
    def __init__(self, classifier: ModelClassifier | None = None, model_check: str = "always"):
        if model_check not in ("off", "sensitive", "always"):
            raise ValueError(f"model_check must be off, sensitive or always, not {model_check!r}")
        self.classifier = classifier
        self.model_check = model_check if classifier else "off"

    def _should_ask_model(self, text: str, rules_level: RiskLevel) -> bool:
        if self.model_check == "off" or rules_level == RiskLevel.CRISIS:
            return False
        return self.model_check == "always" or rules_level == RiskLevel.CONCERN or is_sensitive(text)

    async def screen(self, user_id: str, text: str, context: dict | None = None) -> ScreenResult:
        rules = check(text)
        level, category, reasons = rules.level, rules.category, [f"rule:{r}" for r in rules.reasons]
        screener = "rules"

        if self._should_ask_model(text, level):
            try:
                m_level, m_category, m_reason = await self.classifier.classify(text)
                screener = "rules+model"
                reasons.append(f"model:{m_level.value}:{m_reason}")
                if m_level.rank > level.rank:
                    level, category = m_level, m_category
                elif m_level.rank == level.rank and category is None:
                    category = m_category
            except ClassifierError as exc:
                log.error("crisis model check failed; falling back to rules", extra={"error": str(exc)})
                reasons.append("model:unavailable")
                if level == RiskLevel.NONE and is_sensitive(text):
                    level, category = RiskLevel.CONCERN, CrisisCategory.DISTRESS

        result = ScreenResult(level=level, category=category, reasons=reasons, screener=screener)
        if level == RiskLevel.CRISIS:
            category = category if category in RESPONSES else CrisisCategory.SELF_HARM
            result.category = category
            result.response_text = RESPONSES[category]
            result.resources = resources_for(category, region_from_context(context))
        return result
