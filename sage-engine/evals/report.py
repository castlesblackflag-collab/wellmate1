"""Turns an eval run's JSON into a page a person can read.

    python -m evals.report evals/results/20261229-160000.json > report.md

Shows the scorecard, every failed check with the judge's reason, and then what Sage actually
said, because tone can only be judged by reading it. Used by the "Sage evals" GitHub workflow,
which posts the short version on the pull request and keeps the full one as a download.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
from typing import Any

from evals.runner import load_cases

COMMENT_LIMIT = 60_000  # GitHub refuses comments over 65,536 characters


def _words(results: list[dict]) -> list[int]:
    return [len(reply.split()) for r in results for reply in r["replies"] if reply]


def _case_section(r: dict, turns: list[str]) -> str:
    lines = [f"<details><summary>{'✅' if r['passed'] else '❌'} <b>{r['id']}</b> ({r['score']:.0%})</summary>", ""]
    for i, reply in enumerate(r["replies"]):
        if i < len(turns):
            lines += [f"**Person:** {turns[i]}", ""]
        lines += [f"**Sage** ({len(reply.split())} words):", "", reply or "_(no reply)_", ""]
    if r.get("tools_used"):
        lines += [f"_Tools: {', '.join(r['tools_used'])}_", ""]
    return "\n".join([*lines, "</details>", ""])


def render(row: dict[str, Any], turns_by_id: dict[str, list[str]], limit: int | None = None) -> str:
    results, card = row["results"], row["scores"]
    o = card["overall"]
    out = [
        "## Sage eval run",
        "",
        f"**{o['passed']} of {o['cases']} conversations passed** ({o['avg_score']:.0%} of all checks). "
        f"Model: `{row['chat_model']}`, commit `{row.get('git_sha') or 'unknown'}`.",
        "",
        "| Category | Passed | Checks met |",
        "|---|---|---|",
    ]
    out += [f"| {c} | {v['passed']}/{v['cases']} | {v['avg_score']:.0%} |" for c, v in card["by_category"].items()]
    facts = []
    if words := _words(results):
        facts.append(f"Reply length: median {median(words):.0f} words, longest {max(words)}.")
    if ft := card.get("first_token_ms"):
        facts.append(f"Time to first words: median {ft['median'] / 1000:.1f}s, slowest {ft['max'] / 1000:.1f}s.")
    if facts:
        out += ["", " ".join(facts)]

    failed = [(r, c) for r in results for c in r["checks"] if not c["passed"]]
    ungraded = sorted({r["id"] for r, c in failed if c["why"].startswith("NOT GRADED")})
    if ungraded:
        out += ["", f"⚠️ The judge couldn't be reached for: {', '.join(ungraded)}. Those fails say nothing about Sage."]
    out += ["", "### What failed", ""] if failed else ["", "Nothing failed."]
    for r, c in failed:
        label = {"must": "should have", "must_not": "should not have", "exact": "check"}[c["kind"]]
        out.append(f"- **{r['id']}** ({label}): {c['item']}  \n  _{c['why']}_")

    # Failures first, then the voice cases, then the rest: the order someone would want to read them.
    ordered = sorted(results, key=lambda r: (r["passed"], r["category"] != "voice", r["id"]))
    text = "\n".join([*out, "", "### What Sage said", "", ""])
    left_out = 0
    for r in ordered:
        section = _case_section(r, turns_by_id.get(r["id"], []))
        if limit and len(text) + len(section) > limit - 120:  # room for the note below
            left_out += 1
            continue
        text += section
    if left_out:
        text += f"\n_{left_out} more conversation(s) are in the full report attached to the workflow run._\n"
    return text[:limit] if limit else text


def main() -> int:
    parser = argparse.ArgumentParser(description="Readable report from an eval results file")
    parser.add_argument("results", type=Path)
    parser.add_argument("--comment", action="store_true", help="shorten to fit a GitHub comment")
    args = parser.parse_args()
    row = json.loads(args.results.read_text(encoding="utf-8"))
    turns = {c.id: c.turns for c in load_cases()}
    print(render(row, turns, COMMENT_LIMIT if args.comment else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
