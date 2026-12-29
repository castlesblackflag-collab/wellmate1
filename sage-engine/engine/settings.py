"""All configuration comes from environment variables.

On Cloud Run, secrets are stored in Secret Manager and exposed to the service as
environment variables (Cloud Run console: Edit & deploy new revision > Variables & Secrets),
so this code never talks to Secret Manager directly and never sees a key in the repo.
Locally, the same variables come from a `.env` file that git ignores.

See `.env.example` for the full list and `config/secrets-inventory.md` for where each one lives.
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:8080",
    "https://thewellmate.live",
    "https://www.thewellmate.live",
    "https://wellmate-i.web.app",
    "https://wellmate-i.firebaseapp.com",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    # Where we're running. "production" switches on the strictest checks.
    environment: Literal["local", "staging", "production"] = "local"
    log_level: str = "INFO"

    # Google Cloud
    gcp_project_id: str = "wellmate-i"
    gcp_region: str = "us-central1"
    # Where Claude requests are processed. "us" keeps processing inside the United States while
    # spreading load across US regions. "global" is about 10% cheaper but gives no guarantee about
    # where health data is processed, so we don't use it. A single region (e.g. "us-east5") also works.
    model_region: str = "us"
    # Where Gemini requests go. "us" is the US multi-region: processing stays inside the United
    # States. Checked 16 Dec 2026 (scripts/gemini_check.py): the Gemini 4 models answer from "us"
    # and "global" but not from us-central1. Like Claude, we don't use "global" for health data.
    gemini_region: str = "us"
    # Where embedding requests go (text-embedding-005 works here; the library was indexed with it).
    google_model_region: str = "us-central1"

    # Language layer (D22): Gemini on Vertex AI. IDs confirmed in Model Garden, 15 Dec 2026.
    # The chat model talks to people; the background model does summaries, the crisis model
    # check and eval judging. The Claude adapter stays only for comparison, not for real users.
    chat_provider: Literal["claude", "gemini", "fake"] = "gemini"
    chat_model: str = "gemini-4-neon"
    background_provider: Literal["claude", "gemini", "fake"] = "gemini"
    # Background: gemini-3.5-flash-lite. The crisis model check must answer within 4s; in the US
    # region gemini-4-hydrogen took 12-22s (any thinking level), Flash Lite 1.2-2.3s, and both
    # judged the test messages the same (scripts/gemini_check.py --crisis, 17 Dec 2026).
    background_model: str = "gemini-3.5-flash-lite"
    # Gemini 4 thinks before answering, and the thinking counts toward its output limit. Without
    # room for it, replies were cut off mid-sentence and the 120-token crisis model check failed
    # every time (eval run, 16 Dec 2026). The headroom is added on top of each caller's limit, so
    # that limit applies to the visible answer. "low" keeps replies fast and cheap; the bake-off
    # can compare levels (minimal, low, medium, high, xhigh).
    gemini_thinking_level: Literal["minimal", "low", "medium", "high", "xhigh"] = "low"
    gemini_thinking_headroom: int = 4096
    # A short-lived Google access token for Claude calls, used only by deploy/cloud_shell_evals.sh
    # (Cloud Shell's built-in login works for gcloud but not for the Claude SDK). Cloud Run never
    # sets it and uses its service account instead.
    vertex_access_token: str | None = None

    # Firebase Auth (the app's sign-in). Only the project ID is needed to verify user tokens.
    firebase_project_id: str = "wellmate-i"
    # Local development only: skip token checks and treat every request as a test user.
    auth_disabled: bool = False

    # Supabase
    supabase_url: str | None = None
    supabase_service_key: SecretStr | None = None

    # Outside services for tools (all optional until the matching tool is built)
    ncbi_api_key: SecretStr | None = None
    web_search_api_key: SecretStr | None = None
    google_places_api_key: SecretStr | None = None
    # The running Provider Finder service (app/ in this repo). find_provider appears only when set.
    provider_finder_url: str | None = None

    # Embeddings for knowledge search (WS3). The vector size must match the database column.
    # Knowledge library file baked into the deployed image (see engine/library_job.py).
    library_file: str = "data/working/library.jsonl.gz"
    # How long each scheduled load-library call may work. Below the Cloud Run request timeout
    # (600s, set by the deploy script) and the scheduler's attempt deadline.
    library_job_seconds: float = 480.0
    embedding_model: str = "text-embedding-005"
    embedding_dimensions: int = 768

    # Conversation behavior
    # Master switch for /v1/chat. Even when true, chat only runs once a crisis screen is
    # registered in safety/__init__.py; the engine refuses to talk without one.
    chat_enabled: bool = False
    max_output_tokens: int = 1500
    # The crisis screen's model check: "sensitive" runs it when a message contains risk-related
    # words (the default), "always" on every message, "off" uses the rules alone.
    crisis_model_check: Literal["off", "sensitive", "always"] = "sensitive"
    crisis_model_timeout_seconds: float = 4.0
    max_tool_rounds: int = 5  # how many times Sage may call tools before it must answer
    history_messages: int = 30  # recent messages sent to the model each turn
    # Search the library for each message while the crisis screen runs, and hand the model the
    # close matches up front, so it doesn't spend a whole round deciding to search.
    library_prefetch: bool = True
    library_prefetch_results: int = 4
    library_prefetch_min_similarity: float = 0.45
    # Offer Sage a few jokes from persona/jokes.txt on light turns (engine/humor.py decides when).
    humor_enabled: bool = True
    summary_count: int = 3  # past-session summaries included in context
    idle_minutes_before_close: int = 30  # background job closes and summarizes after this

    # Model prices in USD per million tokens, used to log cost per turn. Fill in from the
    # Vertex AI pricing page, e.g. {"claude-sonnet-5-5": {"input": 0, "output": 0, "cache_read": 0}}.
    # Models not listed here are logged with cost left blank rather than a guess.
    model_prices: dict[str, dict[str, float]] = {}

    # Background jobs (called by Cloud Scheduler with a Google-signed token)
    job_audience: str | None = None  # the engine's Cloud Run URL
    job_invoker_email: str | None = None  # the service account Cloud Scheduler uses

    # Browsers allowed to call the engine. Lovable preview hosts change, so they can be
    # allowed with a pattern instead, e.g. ALLOWED_ORIGIN_REGEX=https://.*\.lovable\.app
    allowed_origins: list[str] = DEFAULT_ORIGINS
    allowed_origin_regex: str | None = None

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.environment == "production":
            if self.auth_disabled:
                raise ValueError("AUTH_DISABLED must never be true in production.")
            if "fake" in (self.chat_provider, self.background_provider):
                raise ValueError("The fake model provider is for tests only, not production.")
        return self

    def region_for(self, provider: str) -> str:
        if provider == "claude":
            return self.model_region
        if provider == "gemini":
            return self.gemini_region
        return self.google_model_region

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
