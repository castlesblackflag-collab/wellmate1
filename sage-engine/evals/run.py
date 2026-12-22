"""Run the eval suite and print a scorecard.

    python -m evals.run                      # every case, live models (needs a Google login)
    python -m evals.run --category safety    # one category
    python -m evals.run --case evals/cases/example-sleep-checkin.yaml
    python -m evals.run --offline            # no model calls: plumbing and exact checks only
    python -m evals.run --save               # also store the scorecard in sage_eval_runs

Live runs use the chat model from settings for Sage's replies and, by default, the same model
as the judge. Use --judge-model to grade with a different one. Results are also written to
evals/results/ (ignored by git) as JSON.
"""

import argparse
import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from engine.model_adapter import FakeAdapter, get_adapter
from engine.settings import get_settings
from engine.types import ModelStop, TextDelta
from evals.runner import Transcript, exact_checks, load_cases, run_all, to_row
from safety.screen import SageCrisisScreen

RESULTS_DIR = Path(__file__).parent / "results"


def _git_sha() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _print_card(results, card) -> None:
    o = card["overall"]
    print(
        f"\nOverall: {o['passed']}/{o['cases']} cases passed ({o['pass_rate']:.0%}), "
        f"average {o['avg_score']:.0%} of checks"
    )
    for cat, c in card["by_category"].items():
        print(f"  {cat:<18} {c['passed']}/{c['cases']} passed, average {c['avg_score']:.0%}")
    failed = [r for r in results if not r.passed]
    if failed:
        print("\nWhat failed:")
        for r in failed:
            for c in r.checks:
                if not c.passed:
                    print(f"  {r.id}: [{c.kind}] {c.item}\n      {c.why}")
    if card.get("first_token_ms"):
        ft = card["first_token_ms"]
        print(
            f"\nTime to first words: median {ft['median'] / 1000:.1f}s, "
            f"slowest {ft['max'] / 1000:.1f}s (goal: about 2s)"
        )
    if card["cost_usd"]:
        print(f"\nCost of Sage's replies: ${card['cost_usd']:.4f} (judge calls not included)")
    steps = card.get("step_ms") or {}
    if steps:
        print("\nWhere the time goes (median per turn, slowest, turns with that step):")
        for step, t in list(steps.items())[:12]:
            label = _step_label(step)
            print(f"  {label:<38} {t['median'] / 1000:5.1f}s  (slowest {t['max'] / 1000:.1f}s, {t['turns']} turns)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Sage's eval cases")
    parser.add_argument("--case", type=Path, action="append", help="a case file or folder (repeatable)")
    parser.add_argument("--category", help="only cases in this category")
    parser.add_argument("--offline", action="store_true", help="no model calls; exact checks only")
    parser.add_argument("--judge-model", help="model ID for the judge (default: the chat model)")
    parser.add_argument("--save", action="store_true", help="store the scorecard in sage_eval_runs")
    parser.add_argument("--notes", help="a note stored with the run, e.g. what changed")
    args = parser.parse_args()

    s = get_settings()
    cases = load_cases(args.case, args.category)
    if not cases:
        print("No cases found.")
        return 1

    build_tools = None
    if args.offline:
        model = FakeAdapter(script=[TextDelta(text="(offline run: no model reply)"), ModelStop(reason="end_turn")])
        # An offline judge has nothing to grade, so must/must_not lines are left out.
        for c in cases:
            c.must, c.must_not = [], []
        skipped = [c.id for c in cases if not exact_checks(c, Transcript())]
        cases = [c for c in cases if c.id not in skipped]
        if skipped:
            print(f"Offline: skipping {len(skipped)} case(s) that only have judged checks: {', '.join(skipped)}")
        if not cases:
            return 0
        judge_model = model
        screen = SageCrisisScreen(classifier=None, model_check="off")
    else:
        from safety import get_crisis_screen
        from tools import build_registry

        model = get_adapter(s.chat_provider, s.chat_model, s.region_for(s.chat_provider), s.gcp_project_id)
        judge_id = args.judge_model or s.chat_model
        judge_model = get_adapter(s.chat_provider, judge_id, s.region_for(s.chat_provider), s.gcp_project_id)
        screen = get_crisis_screen(s)
        supabase = embedder = None
        if s.supabase_configured:
            from engine.db import get_supabase
            from engine.embeddings import VertexEmbedder

            supabase = get_supabase()
            embedder = VertexEmbedder(
                s.embedding_model, s.embedding_dimensions, s.gcp_project_id, s.google_model_region
            )

        def build_tools(memory):
            # The knowledge library is shared reference data, so live evals search the real one.
            # Memory tools write only to the case's in-memory store.
            return build_registry(s, memory=memory, supabase=supabase, embedder=embedder)

    print(f"Running {len(cases)} case(s){' offline' if args.offline else f' with {model.model}'}\n")
    kwargs = {"build_tools": build_tools} if build_tools else {}
    results, card = asyncio.run(
        run_all(cases, settings=s, model=model, judge_model=judge_model, screen=screen, **kwargs)
    )
    _print_card(results, card)

    row = to_row(results, card, chat_model=model.model, git_sha=_git_sha(), notes=args.notes)
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now(UTC):%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps(row, indent=2, default=str))
    print(f"\nFull results: {out}")

    if args.save:
        if args.offline:
            print("Not saved: offline runs don't go in sage_eval_runs.")
        else:
            from engine.db import get_supabase

            get_supabase().table("sage_eval_runs").insert(json.loads(json.dumps(row, default=str))).execute()
            print("Saved to sage_eval_runs.")
    return 0 if card["overall"]["passed"] == card["overall"]["cases"] else 1


if __name__ == "__main__":
    sys.exit(main())


_STEP_LABELS = {
    "setup": "Before the model starts (all setup)",
    "crisis_screen": "Crisis screen",
    "context": "Memory, goals and Age Well",
    "save_and_history": "Saving the message + history",
    "library_search": "Library search (up front)",
}


def _step_label(step: str) -> str:
    if step in _STEP_LABELS:
        return _STEP_LABELS[step]
    if step.startswith("model_round_") and step.endswith("_to_first_words"):
        return f"Model round {step.split('_')[2]}: to first words"
    if step.startswith("model_round_"):
        return f"Model round {step.split('_')[2]}: whole round"
    if step.startswith("tool_"):
        return f"Tool: {step[5:]}"
    return step
