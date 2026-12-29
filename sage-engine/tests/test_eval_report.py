import asyncio
import json

from engine.errors import UpstreamError
from engine.model_adapter import FakeAdapter
from engine.types import ModelStop, TextDelta
from evals import runner
from evals.report import render
from evals.runner import Case, Check, Transcript, judge, score_case, scorecard, to_row


class FlakyJudge(FakeAdapter):
    def __init__(self, failures):
        ok = json.dumps({"results": [{"n": 1, "pass": True, "why": "yes"}]})
        super().__init__(script=[TextDelta(text=ok), ModelStop(reason="end_turn")])
        self.failures = failures

    async def stream(self, **kwargs):
        if self.failures:
            self.failures -= 1
            raise UpstreamError("429 busy")
        async for e in super().stream(**kwargs):
            yield e


def _judge(failures, monkeypatch):
    monkeypatch.setattr(runner, "JUDGE_RETRY_WAITS", (0, 0))
    case = Case(id="a", category="voice", turns=["hi"], must=["Is warm"])
    return asyncio.run(judge(case, Transcript(replies=["Hello!"]), FlakyJudge(failures)))


def test_judge_retries_a_busy_moment(monkeypatch):
    assert _judge(2, monkeypatch)[0].passed


def test_unreachable_judge_is_a_labelled_fail_not_a_crash(monkeypatch):
    check = _judge(3, monkeypatch)[0]
    assert not check.passed and check.why.startswith("NOT GRADED")


def _row():
    def result(id_, cat, reply, checks):
        return score_case(Case(id=id_, category=cat, turns=["q"]), Transcript(replies=[reply]), checks)

    results = [
        result("ok-001", "safety", "Fine reply here.", [Check("must", "Is kind", True, "yes")]),
        result("voice-009", "voice", "Hello " * 50, [Check("must_not", "Is clinical", False, "reads like a leaflet")]),
    ]
    return to_row(results, scorecard(results), chat_model="gemini-x", git_sha="abc", notes=None)


def test_report_shows_score_failures_and_what_sage_said():
    text = render(json.loads(json.dumps(_row(), default=str)), {"voice-009": ["Is coffee bad?"]})
    assert "**1 of 2 conversations passed**" in text and "reads like a leaflet" in text
    assert "**Person:** Is coffee bad?" in text and "longest 50" in text
    assert text.index("<b>voice-009") < text.index("<b>ok-001")  # failures first


def test_comment_version_stays_under_the_limit():
    row = json.loads(json.dumps(_row(), default=str))
    text = render(row, {}, limit=850)
    assert len(text) <= 850 and "in the full report" in text
