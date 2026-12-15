import asyncio

from engine.types import ModelStop, TextDelta, Usage
from scripts import gemini_check


class _Answering:
    def __init__(self, *args, **kwargs):
        pass

    async def stream(self, **kwargs):
        yield TextDelta(text="ready")
        yield ModelStop(reason="end_turn", usage=Usage())


class _Failing:
    def __init__(self, *args, **kwargs):
        pass

    async def stream(self, **kwargs):
        raise RuntimeError("404 model not found in us-central1")
        yield  # pragma: no cover


def test_pass_when_the_model_answers(monkeypatch):
    monkeypatch.setattr(gemini_check, "GeminiVertexAdapter", _Answering)
    assert asyncio.run(gemini_check.try_one("gemini-4-neon", "us-central1", "proj", 5)) == ("PASS", "ready")


def test_fail_shows_the_error(monkeypatch):
    monkeypatch.setattr(gemini_check, "GeminiVertexAdapter", _Failing)
    status, detail = asyncio.run(gemini_check.try_one("gemini-4-neon", "us-central1", "proj", 5))
    assert status == "FAIL"
    assert "not found in us-central1" in detail
