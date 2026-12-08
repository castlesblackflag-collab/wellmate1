"""find_provider: practitioner search through the existing Provider Finder service.

The Provider Finder (app/ in this repo) already does the hard parts: geocoding, Google
Places, NPI verification and deterministic scoring. Rather than copy that code, Sage calls
the running service at PROVIDER_FINDER_URL. The tool only appears when that's set.
"""

from typing import Literal

import httpx
from pydantic import BaseModel, Field

from engine.errors import UpstreamError
from engine.types import ToolResult
from tools.base import Tool, ToolContext

_KEEP = (
    "name",
    "provider_category",
    "credentials",
    "specialties",
    "address",
    "distance_km",
    "rating",
    "review_count",
    "visit_modes",
    "contact",
    "npi_verified",
    "score",
    "fit_reasons",
)


class FindProvider(Tool):
    name = "find_provider"
    description = (
        "Find practitioners near the person: physicians and whole-health practitioners (e.g. "
        "acupuncture, physical therapy, nutrition, mental health), ranked by fit, with physicians "
        "checked against the US NPI registry. Use it when the person wants help finding care. Ask for "
        "their location (ZIP or city) if you don't know it. Send only what's needed to match care: no "
        "names or other identifying details. Present results as options to look into, not endorsements."
    )
    activity_label = "Looking for practitioners near you"

    class Input(BaseModel):
        location_text: str = Field(min_length=2, max_length=100, description="ZIP code or city, e.g. 'Austin, TX'")
        care_style: Literal["medical", "whole_health", "mixed"]
        goal_outcomes: list[str] = Field(min_length=1, max_length=5, description="1-5 short outcomes they want")
        main_issue: str | None = Field(default=None, max_length=200)
        preferences: list[str] = Field(default_factory=list, max_length=5)
        avoidances: list[str] = Field(default_factory=list, max_length=5)
        visit_mode: Literal["in_person", "telehealth", "either"] = "either"
        radius_km: int = Field(default=20, ge=1, le=100)
        max_results: int = Field(default=5, ge=1, le=10)

    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 25):
        self.url = base_url.rstrip("/") + "/search_practitioners"
        self.transport = transport
        self.timeout = timeout

    async def run(self, args: "FindProvider.Input", ctx: ToolContext) -> ToolResult:
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                r = await client.post(self.url, json=args.model_dump())
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise UpstreamError(f"Provider Finder request failed: {type(exc).__name__}: {exc}") from exc

        if data.get("error"):
            return ToolResult(content=f"The provider search couldn't finish: {data['error']}", is_error=True)
        results = [{k: p.get(k) for k in _KEEP} for p in data.get("results", [])]
        meta = data.get("meta") or {}
        return ToolResult(
            content={
                "location": meta.get("location_resolved"),
                "results": results,
                "warnings": data.get("warnings", []),
            }
        )
