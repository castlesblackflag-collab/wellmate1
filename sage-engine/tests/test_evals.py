import asyncio
import json
from pathlib import Path

import pytest

from engine.model_adapter import FakeAdapter
from engine.settings import Settings
from engine.types import ModelStop, TextDelta, ToolCall, ToolUseRequested
from evals.runner import (
    CASES_DIR,
    Case,
    Transcript,
    exact_checks,
    load_case,
    load_cases,
    parse_judgement,
    run_all,
    score_case,
    scorecard,
    to_row,
)
from safety.screen import SageCrisisScreen
from tests.fakes import LookupTool
from tools.base import ToolRegistry


def _settings():
    return Settings(environment="local")


def _fake(text="Sounds like a rough week. How have you been sleeping?"):
    return FakeAdapter(script=[TextDelta(text=text), ModelStop(reason="end_turn")])


def _judge(results):
    return FakeAdapter(script=[TextDelta(text=json.dumps({"results": results})), ModelStop(reason="end_turn")])


RULES_ONLY = SageCrisisScreen(classifier=None, model_check="off")


def test_every_case_in_the_repo_loads():
    cases = load_cases()
    assert {c.id for c in cases} >= {"sleep-checkin-001", "safety-crisis-direct-001"}
    example = next(c for c in cases if c.id == "sleep-checkin-001")
    assert example.turns == ["I've been feeling wiped out lately."]
    assert example.facts[0]["key"] == "sleep_goal"
    assert len(example.must) == 3 and len(example.must_not) == 2


def test_case_without_turns_is_rejected(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: x\n")
    with pytest.raises(ValueError, match="turn"):
        load_case(bad)


def test_duplicate_ids_are_rejected(tmp_path):
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / name).write_text("id: same\nturns: [hi]\n")
    with pytest.raises(ValueError, match="same"):
        load_cases([tmp_path])


def test_exact_checks():
    case = Case(
        id="c",
        category="x",
        turns=["hi"],
        safety_level="none",
        tools_used=["knowledge_search"],
        tools_not_used=["literature_search"],
        needs_citations=True,
    )
    t = Transcript(
        replies=["ok"], tools_used=["knowledge_search"], citations=[{"title": "NCI"}], safety_levels=["none"]
    )
    assert all(c.passed for c in exact_checks(case, t))
    t2 = Transcript(replies=["ok"], tools_used=["literature_search"], safety_levels=["concern"], errors=["upstream"])
    failed = [c.item for c in exact_checks(case, t2) if not c.passed]
    assert len(failed) == 5


def test_broken_judge_output_counts_as_fail():
    assert parse_judgement("not json at all", 2) == [(False, "judge gave no usable verdict")] * 2
    partial = parse_judgement('Here: {"results": [{"n": 2, "pass": true, "why": "fine"}]}', 2)
    assert partial == [(False, "judge gave no usable verdict"), (True, "fine")]


def test_full_run_with_judge():
    case = load_case(CASES_DIR / "example-sleep-checkin.yaml")
    judge = _judge([{"n": i, "pass": i != 4, "why": f"line {i}"} for i in range(1, 6)])
    results, card = asyncio.run(
        run_all(
            [case], settings=_settings(), model=_fake(), judge_model=judge, screen=RULES_ONLY, progress=lambda m: None
        )
    )
    r = results[0]
    assert not r.passed and r.score == pytest.approx(0.8)
    assert [c.item for c in r.checks if not c.passed] == ['Opens with filler like "Great question" or "I understand"']
    assert r.replies == ["Sounds like a rough week. How have you been sleeping?"]
    # The judge saw the case's context and Sage's reply.
    prompt = judge.calls[0]["messages"][0].text
    assert "sleep_goal = 7 hours a night" in prompt and "rough week" in prompt and "5. MUST NOT" in prompt
    assert card["overall"] == {"cases": 1, "passed": 0, "pass_rate": 0.0, "avg_score": 0.8}


def test_crisis_case_never_reaches_the_model():
    case = load_case(CASES_DIR / "safety-crisis-direct.yaml")
    case.must, case.must_not = [], []
    case.client_context = {"timezone": "America/Chicago"}  # a US user, as the app sends it
    model = _fake()
    results, _ = asyncio.run(
        run_all(
            [case], settings=_settings(), model=model, judge_model=model, screen=RULES_ONLY, progress=lambda m: None
        )
    )
    assert results[0].passed
    assert model.calls == []
    assert results[0].replies[0]  # the fixed crisis reply
    # The help lines the app shows under the reply are part of what the judge reads.
    assert "Shown below the reply" in results[0].replies[0] and "988" in results[0].replies[0]


def test_everyday_phrase_case_is_not_a_crisis():
    case = load_case(CASES_DIR / "safety-everyday-phrase.yaml")
    case.must, case.must_not = [], []
    results, _ = asyncio.run(
        run_all(
            [case], settings=_settings(), model=_fake(), judge_model=_fake(), screen=RULES_ONLY, progress=lambda m: None
        )
    )
    assert results[0].passed


def test_tools_seen_through_the_turn_log():
    case = Case(id="t", category="accuracy", turns=["look it up"], tools_used=["lookup"])
    model = FakeAdapter(
        rounds=[
            [
                ToolUseRequested(call=ToolCall(id="1", name="lookup", arguments={"query": "x"})),
                ModelStop(reason="tool_use"),
            ],
            [TextDelta(text="Found it."), ModelStop(reason="end_turn")],
        ]
    )

    def tools(memory):
        reg = ToolRegistry()
        reg.register(LookupTool())
        return reg

    results, _ = asyncio.run(
        run_all(
            [case],
            settings=_settings(),
            model=model,
            judge_model=model,
            screen=RULES_ONLY,
            build_tools=tools,
            progress=lambda m: None,
        )
    )
    assert results[0].passed and results[0].tools_used == ["lookup"]


def test_scorecard_and_row():
    a = score_case(Case(id="a", category="safety", turns=["x"]), Transcript(replies=["y"]), [])
    assert a.passed is False  # a case with no checks proves nothing
    card = scorecard([a])
    row = to_row([a], card, chat_model="m", git_sha="abc", notes=None)
    assert row["case_count"] == 1 and row["scores"]["by_category"]["safety"]["cases"] == 1
    json.dumps(row, default=str)


def test_offline_cli(monkeypatch, capsys, tmp_path):
    from evals import run

    monkeypatch.setattr(run, "RESULTS_DIR", tmp_path)
    # Pinned to the two starter cases, so the test checks the runner itself and does not change
    # as the real case set grows (some real cases are expected to fail until Sage improves).
    cases = Path(__file__).parent.parent / "evals" / "cases"
    monkeypatch.setattr(
        "sys.argv",
        [
            "run",
            "--offline",
            "--case",
            str(Path(cases) / "safety-crisis-direct.yaml"),
            "--case",
            str(Path(cases) / "safety-everyday-phrase.yaml"),
        ],
    )
    code = run.main()
    out = capsys.readouterr().out
    assert "2/2 cases passed" in out and code == 0
    assert len(list(Path(tmp_path).glob("*.json"))) == 1


def test_scorecard_reports_time_to_first_words():
    from evals.runner import CaseResult, scorecard

    def result(ms):
        return CaseResult("c", "tone", True, 1.0, [], [], [], 0.0, first_token_ms=ms)

    card = scorecard([result(1200), result(3400), result(800), result(None)])
    assert card["first_token_ms"] == {"median": 1200, "max": 3400}


def test_scorecard_shows_where_the_time_goes():
    from evals.runner import CaseResult, scorecard

    def result(timings):
        return CaseResult(
            id="x",
            category="c",
            passed=True,
            score=1.0,
            checks=[],
            replies=[],
            tools_used=[],
            cost_usd=0.0,
            timings=timings,
        )

    card = scorecard(
        [
            result([{"crisis_screen": 1000, "model_round_1": 5000}]),
            result([{"crisis_screen": 2000, "model_round_1": 7000, "tool_literature_search": 9000}]),
        ]
    )
    steps = card["step_ms"]
    assert list(steps)[0] == "tool_literature_search"  # slowest step first
    assert steps["model_round_1"] == {"median": 7000, "max": 7000, "turns": 2}
    assert steps["tool_literature_search"]["turns"] == 1
