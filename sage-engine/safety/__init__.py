"""Safety checks that run around the model, starting with the crisis screen."""

from engine.settings import Settings, get_settings
from safety.crisis import CrisisScreen


def get_crisis_screen(settings: Settings | None = None) -> CrisisScreen | None:
    """The crisis screen Sage uses for every message (rules plus the model check).

    /v1/chat runs only when this returns a screen AND CHAT_ENABLED is true. Keep CHAT_ENABLED
    off for real users until the replies and help lines in safety/responses.py have had a
    person's review and the red-team evals pass.
    """
    from engine.model_adapter import get_adapter
    from safety.classifier import ModelClassifier
    from safety.screen import SageCrisisScreen

    s = settings or get_settings()
    classifier = None
    if s.crisis_model_check != "off":
        adapter = get_adapter(
            s.background_provider, s.background_model, s.region_for(s.background_provider), s.gcp_project_id
        )
        classifier = ModelClassifier(adapter, timeout_seconds=s.crisis_model_timeout_seconds)
    return SageCrisisScreen(classifier=classifier, model_check=s.crisis_model_check)
