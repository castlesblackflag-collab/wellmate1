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

from engine.model_adapter import GeminiVertexAdapter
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
                messages=[ChatMessage(role="user", content="Reply with the single word: ready")],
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


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="+", default=MODELS)
    parser.add_argument("--locations", nargs="+", default=LOCATIONS)
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()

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
