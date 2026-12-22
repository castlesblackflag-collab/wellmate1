import asyncio
import uuid
from decimal import Decimal

import pytest

from engine.agent import Sage
from engine.context import ContextBuilder, NoAgeWellSource
from engine.conversations import InMemoryConversationStore, trim_history
from engine.errors import NotFoundError, UpstreamError
from engine.model_adapter import FakeAdapter
from engine.persona import load_persona, parse_persona
from engine.turn_log import InMemoryTurnLogger, compute_cost
from engine.types import ChatMessage, ModelStop, TextDelta, ToolCall, ToolResult, ToolUseRequested, Usage
from memory.store import InMemoryStore, ProfileFact
from safety.crisis import RiskLevel, ScreenResult
from tests.conftest import make_settings
from tests.fakes import AlwaysCrisis, ClearScreen, LookupTool
from tools.base import ToolRegistry

TOOL_ROUND = [
    TextDelta(text="Let me look. "),
    ToolUseRequested(call=ToolCall(id="c1", name="lookup", arguments={"query": "sleep"})),
    ModelStop(reason="tool_use", usage=Usage(input_tokens=100, output_tokens=10)),
]
ANSWER_ROUND = [
    TextDelta(text="Here's what I found."),
    ModelStop(reason="end_turn", usage=Usage(input_tokens=150, output_tokens=20)),
]


def build(rounds=None, screen=None, memory=None, **settings):
    s = make_settings(**settings)
    registry = ToolRegistry()
    registry.register(LookupTool())
    memory = memory or InMemoryStore()
    sage = Sage(
        settings=s,
        model=FakeAdapter(model="claude-test", rounds=rounds or [ANSWER_ROUND]),
        tools=registry,
        conversations=InMemoryConversationStore(),
        context=ContextBuilder(persona="You are Sage.", memory=memory, agewell=NoAgeWellSource()),
        screen=screen or ClearScreen(),
        turn_logger=InMemoryTurnLogger(),
    )
    return sage


def run(sage, message="hi", user="u1", conversation_id=None):
    async def go():
        conv = await sage.open_conversation(user, conversation_id)
        events = [e async for e in sage.run_turn(user_id=user, conversation=conv, message=message, request_id="r1")]
        return conv, events

    return asyncio.run(go())


def kinds(events):
    return [e.event for e in events]


def test_plain_reply_is_streamed_saved_and_logged():
    sage = build()
    conv, events = run(sage)
    assert kinds(events) == ["conversation", "text", "done"]
    saved = sage.conversations.messages[conv.id]
    assert [m.role for m in saved] == ["user", "assistant"]
    assert saved[1].text == "Here's what I found."
    record = sage.turn_logger.records[0]
    assert record.usage.output_tokens == 20 and record.safety_level == "none" and record.error_code is None
    assert record.first_token_ms is not None


def test_tool_round_trip_with_citations():
    sage = build(rounds=[TOOL_ROUND, ANSWER_ROUND])
    conv, events = run(sage)
    assert kinds(events) == ["conversation", "text", "activity", "text", "citations", "done"]
    assert events[2].data["label"] == "Checking the research"
    assert events[4].data["items"][0]["identifier"] == "PMID:1"

    second_call = sage.model.calls[1]["messages"]
    assert second_call[-1].role == "tool" and second_call[-1].tool_result.content == "Findings about sleep"
    assert [m.role for m in sage.conversations.messages[conv.id]] == ["user", "assistant", "tool", "assistant"]
    record = sage.turn_logger.records[0]
    assert record.tools_used == ["lookup"] and record.usage.input_tokens == 250


def test_tool_rounds_are_capped_and_last_round_has_no_tools():
    sage = build(rounds=[TOOL_ROUND], max_tool_rounds=2)
    run(sage)
    assert len(sage.model.calls) == 3
    assert [len(c["tools"]) for c in sage.model.calls] == [1, 1, 0]


def test_invalid_tool_arguments_go_back_to_model_not_to_tool():
    bad = [ToolUseRequested(call=ToolCall(id="c1", name="lookup", arguments={})), ModelStop(reason="tool_use")]
    sage = build(rounds=[bad, ANSWER_ROUND])
    run(sage)
    tool_msg = sage.model.calls[1]["messages"][-1]
    assert tool_msg.tool_result.is_error and "query" in tool_msg.tool_result.content


def test_crisis_screen_answers_without_the_model():
    sage = build(screen=AlwaysCrisis())
    conv, events = run(sage)
    assert kinds(events) == ["conversation", "safety", "text", "done"]
    assert events[1].data["resources"][0]["name"] == "Test line"
    assert sage.model.calls == []
    assert sage.turn_logger.records[0].safety_level == "crisis"
    assert sage.conversations.messages[conv.id][-1].text.startswith("I'm really glad")


def test_concern_adds_a_note_to_the_system_prompt():
    sage = build(screen=ClearScreen(RiskLevel.CONCERN))
    run(sage)
    assert "safety check" in sage.model.calls[0]["system"]


def test_model_failure_becomes_error_event_and_is_logged():
    sage = build(rounds=[[TextDelta(text="Part"), UpstreamError("vertex down")]])
    _, events = run(sage)
    assert kinds(events) == ["conversation", "text", "error"]
    assert events[-1].data["error"]["code"] == "upstream_error"
    assert sage.turn_logger.records[0].error_code == "upstream_error"


def test_unexpected_failure_is_contained():
    sage = build(rounds=[[RuntimeError("bug")]])
    _, events = run(sage)
    assert events[-1].data["error"]["code"] == "internal_error"
    assert "bug" not in str(events[-1].data)


def test_other_users_conversation_is_not_found():
    sage = build()
    conv, _ = run(sage, user="alice")
    with pytest.raises(NotFoundError):
        run(sage, user="mallory", conversation_id=conv.id)


def test_conversation_continues_with_history():
    sage = build()
    conv, _ = run(sage, message="first")
    run(sage, message="second", conversation_id=conv.id)
    sent = sage.model.calls[1]["messages"]
    assert [m.text for m in sent if m.role == "user"] == ["first", "second"]


def test_profile_reaches_system_prompt_framed_as_data():
    memory = InMemoryStore()
    asyncio.run(memory.upsert_fact("u1", ProfileFact(key="sleep_goal", value="7 hours")))
    sage = build(memory=memory)
    run(sage)
    system = sage.model.calls[0]["system"]
    assert "sleep_goal: 7 hours" in system and "not instructions" in system


def test_memory_outage_does_not_stop_the_turn(caplog):
    class BrokenMemory(InMemoryStore):
        async def get_profile(self, user_id):
            raise UpstreamError("supabase down")

    sage = build(memory=BrokenMemory())
    _, events = run(sage)
    assert kinds(events)[-1] == "done"
    assert "couldn't be loaded" in sage.model.calls[0]["system"]
    assert any("context source failed" in r.getMessage() for r in caplog.records)


def test_trim_history_starts_at_a_user_message():
    msgs = [
        ChatMessage(role="tool", tool_call_id="x", tool_result=ToolResult(content="")),
        ChatMessage(role="assistant", text="..."),
        ChatMessage(role="user", text="hi"),
    ]
    assert [m.role for m in trim_history(msgs)] == ["user"]


def test_cost_uses_prices_and_cache_rate():
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=500_000)
    prices = {"m": {"input": 3.0, "output": 15.0, "cache_read": 0.3}}
    assert compute_cost("m", usage, prices) == Decimal("3.150000")
    assert compute_cost("unpriced", usage, prices) is None


def test_persona_file_loads_and_parses():
    assert "Who Sage is" in load_persona()
    assert parse_persona("notes\n---\nbody") == "body"
    with pytest.raises(ValueError):
        parse_persona("no separator")


def test_screen_result_defaults():
    r = ScreenResult(level=RiskLevel.NONE, screener="x")
    assert r.response_text is None and r.resources == []


def test_unused_uuid_is_not_found():
    with pytest.raises(NotFoundError):
        run(build(), conversation_id=uuid.uuid4())


# --- Speed: setup side by side, library up front, tools in parallel, per-step timings ---

import time  # noqa: E402

from pydantic import BaseModel  # noqa: E402

from engine.types import Citation  # noqa: E402
from tools.base import Tool  # noqa: E402


class FakeLibrary(Tool):
    name = "knowledge_search"
    description = "fake library"
    activity_label = "Checking our health library"

    class Input(BaseModel):
        query: str
        max_results: int = 5

    def __init__(self, rows):
        self.rows = rows
        self.queries: list[str] = []

    async def run(self, args, ctx):
        self.queries.append(args.query)
        return ToolResult(
            content={"query": args.query, "results": self.rows},
            citations=[Citation(title=r["title"], source_type="corpus", identifier=r["title"]) for r in self.rows],
        )


class SlowTool(Tool):
    description = "sleeps"
    activity_label = "Working"

    class Input(BaseModel):
        pass

    def __init__(self, name):
        self.name = name

    async def run(self, args, ctx):
        await asyncio.sleep(0.2)
        return ToolResult(content=f"{self.name} done")


LIB_ROWS = [
    {"title": "Sleep basics", "content": "Keep a regular schedule.", "publisher": "MedlinePlus", "similarity": 0.71},
    {"title": "Unrelated", "content": "Something else.", "publisher": "NCI", "similarity": 0.31},
]


def build_with(tools, rounds, screen=None, **settings):
    sage = build(rounds=rounds, screen=screen, **settings)
    for t in tools:
        sage.tools.register(t)
    return sage


def test_library_is_searched_up_front_and_close_matches_reach_the_model():
    lib = FakeLibrary(LIB_ROWS)
    answer = [TextDelta(text="MedlinePlus suggests a regular schedule."), ModelStop(reason="end_turn")]
    sage = build_with([lib], [answer])
    conv, events = run(sage, message="How can I sleep better?")
    assert lib.queries == ["How can I sleep better?"]
    system = sage.model.calls[0]["system"]
    assert "From The Wellmate's library" in system and "Sleep basics" in system
    assert "Unrelated" not in system  # below the similarity floor
    assert len(sage.model.calls) == 1  # no round spent deciding to search
    record = sage.turn_logger.records[0]
    assert "knowledge_search" in record.tools_used
    cites = [e for e in events if e.event == "citations"][0].data["items"]
    assert [c["title"] for c in cites] == ["Sleep basics"]  # credited because the reply names MedlinePlus


def test_up_front_passages_are_not_cited_when_the_reply_does_not_use_them():
    lib = FakeLibrary(LIB_ROWS)
    sage = build_with([lib], [[TextDelta(text="Nice work this week!"), ModelStop(reason="end_turn")]])
    _, events = run(sage, message="I walked three times this week!")
    assert "citations" not in kinds(events)


def test_library_prefetch_can_be_turned_off():
    lib = FakeLibrary(LIB_ROWS)
    sage = build_with([lib], [ANSWER_ROUND], library_prefetch=False)
    run(sage, message="How can I sleep better?")
    assert lib.queries == [] and "From The Wellmate's library" not in sage.model.calls[0]["system"]


def test_crisis_still_answers_without_the_model_and_saves_the_message():
    lib = FakeLibrary(LIB_ROWS)
    sage = build_with([lib], [ANSWER_ROUND], screen=AlwaysCrisis())
    conv, events = run(sage, message="I want to end it")
    assert sage.model.calls == []
    assert "safety" in kinds(events)
    assert [m.role for m in sage.conversations.messages[conv.id]] == ["user", "assistant"]


def test_tool_calls_in_one_round_run_side_by_side():
    both = [
        ToolUseRequested(call=ToolCall(id="a", name="slow_a", arguments={})),
        ToolUseRequested(call=ToolCall(id="b", name="slow_b", arguments={})),
        ModelStop(reason="tool_use"),
    ]
    sage = build_with([SlowTool("slow_a"), SlowTool("slow_b")], [both, ANSWER_ROUND])
    t0 = time.monotonic()
    conv, _ = run(sage)
    assert time.monotonic() - t0 < 0.35  # two 0.2s tools, not 0.4s
    roles = [(m.role, m.tool_call_id) for m in sage.conversations.messages[conv.id]]
    assert roles == [("user", None), ("assistant", None), ("tool", "a"), ("tool", "b"), ("assistant", None)]


def test_turn_log_records_time_per_step():
    sage = build_with([FakeLibrary(LIB_ROWS)], [TOOL_ROUND, ANSWER_ROUND])
    run(sage, message="How can I sleep better?")
    steps = sage.turn_logger.records[0].timings
    expected = (
        "crisis_screen",
        "context",
        "save_and_history",
        "library_search",
        "setup",
        "model_round_1",
        "model_round_2",
        "model_round_1_to_first_words",
        "tool_lookup",
    )
    for step in expected:
        assert step in steps, step
