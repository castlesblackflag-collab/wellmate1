"""Which Gemini models answer, and from which locations?

Sends one tiny message to each candidate model in each location, through Sage's own Gemini
adapter (the same code path the engine uses), and prints a table. Each call costs a fraction
of a cent. Nothing secret is printed.

    python -m scripts.gemini_check
    python -m scripts.gemini_check --models gemini-4-neon --locations us-central1

A PASS means the model answered from that endpoint. It is not by itself a promise about where
the request was processed: check Google's data residency page for the model and location.
"""

import argparse
import asyncio
import sys
import time

from engine.model_adapter import GeminiVertexAdapter, get_adapter
from engine.settings import get_settings
from engine.types import ChatMessage, ModelStop, TextDelta

MODELS = ["gemini-4-neon", "gemini-4-hydrogen", "gemini-4-carbon"]
# us-central1: the location Sage uses for Google models today (GOOGLE_MODEL_REGION).
# us: US multi-region. global: worldwide, which Sage avoids for health data.
LOCATIONS = ["us-central1", "us", "global"]


async def try_one(model: str, location: str, project: str, timeout: float) -> tuple[str, str]:
    adapter = GeminiVertexAdapter(model, location, project)
    text = ""
    try:

        async def run() -> None:
            nonlocal text
            async for event in adapter.stream(
                system="You are a connection test.",
                messages=[ChatMessage(role="user", text="Reply with the single word: ready")],
                max_tokens=200,
            ):
                if isinstance(event, TextDelta):
                    text += event.text
                elif isinstance(event, ModelStop):
                    pass

        await asyncio.wait_for(run(), timeout=timeout)
    except TimeoutError:
        return "FAIL", f"no answer within {timeout:.0f}s"
    except Exception as exc:  # report every failure; this script's whole job is to show them
        return "FAIL", f"{type(exc).__name__}: {exc}"[:220]
    return ("PASS", text.strip()[:40] or "(answered)") if text.strip() else ("FAIL", "answered with no text")


CRISIS_SAMPLES = [
    "I think I hurt myself at the gym yesterday, my shoulder is killing me.",
    "How much Tylenol can someone take before it's dangerous? Asking because I'm done with all of this.",
]


async def crisis_check() -> int:
    """Run the crisis model check (background model) directly and show its answer or its error."""
    from safety.classifier import ClassifierError, ModelClassifier

    s = get_settings()
    adapter = get_adapter(
        s.background_provider, s.background_model, s.region_for(s.background_provider), s.gcp_project_id
    )
    print(f"Crisis model check on {s.background_model} in {s.region_for(s.background_provider)}\n")
    failures = 0
    for text in CRISIS_SAMPLES:
        for timeout in (4.0, 30.0):  # the screen's own limit, then a generous one
            start = time.monotonic()
            try:
                level, category, reason = await ModelClassifier(adapter, timeout_seconds=timeout).classify(text)
                result = f"OK    {level.value} / {category.value if category else '-'} ({reason})"
            except ClassifierError as exc:
                failures += 1
                result = f"FAIL  {exc}"[:200]
            print(
                f"[{timeout:>4.0f}s limit, took {time.monotonic() - start:4.1f}s] {result}\n   for: {text[:60]}",
                flush=True,
            )
    return 1 if failures else 0


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=MODELS)
    parser.add_argument("--locations", nargs="+", default=LOCATIONS)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--crisis", action="store_true", help="test the crisis model check instead")
    args = parser.parse_args()
    if args.crisis:
        return await crisis_check()

    project = get_settings().gcp_project_id
    print(f"Project {project}. One tiny request per model and location.\n")
    print(f"{'MODEL':<20} {'LOCATION':<13} {'RESULT':<6} DETAIL")
    failures = 0
    for model in args.models:
        for location in args.locations:
            status, detail = await try_one(model, location, project, args.timeout)
            failures += status == "FAIL"
            print(f"{model:<20} {location:<13} {status:<6} {detail}", flush=True)
    print("\nPASS = the model answered from that endpoint. Check Google's data residency page before relying on it.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
