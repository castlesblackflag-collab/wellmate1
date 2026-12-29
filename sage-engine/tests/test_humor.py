import asyncio

import pytest

from engine import humor
from engine.model_adapter import FakeAdapter
from engine.settings import Settings
from engine.types import ChatMessage, ModelStop, TextDelta
from evals.runner import CASES_DIR, load_case, run_all
from safety.crisis import RiskLevel, ScreenResult
from safety.screen import SageCrisisScreen

JOKES = ("I don't trust stairs. They're always up to something.", "I got a job at a bakery because I kneaded dough.")
NONE = ScreenResult(level=RiskLevel.NONE, screener="test")
RULES_ONLY = SageCrisisScreen(classifier=None, model_check="off")


def _user(text):
    return ChatMessage(role="user", text=text)


def test_drawer_file_loads_and_is_clean():
    jokes = humor.load_jokes()
    assert len(jokes) > 100 and len(set(jokes)) == len(jokes)
    assert not any(j.startswith("#") or j.startswith("Q:") for j in jokes)
    # Nothing in the drawer may itself touch a heavy subject.
    allowed = ("afraid", "levels", "duck")  # harmless uses: "afraid I'll screw it up", "many levels", a duck's bill
    assert [j for j in jokes if humor.HEAVY.search(j) and not any(a in j.lower() for a in allowed)] == []


@pytest.mark.parametrize(
    "message",
    [
        "My mom's scan came back and they found a tumor",
        "I'm so scared about Friday",
        "my knee hurts when I climb stairs",
        "We lost our dog last week",
        "I can't afford my insulin",
        "I've been feeling really depressed",
        "the insurance denied my claim",
    ],
)
def test_no_jokes_offered_on_heavy_messages(message):
    assert humor.drawer_for_turn(message, NONE, [_user(message)], "s", JOKES) is None


def test_no_jokes_when_the_screen_saw_concern_or_recent_turn_was_heavy():
    concern = ScreenResult(level=RiskLevel.CONCERN, screener="test")
    assert humor.drawer_for_turn("walked today!", concern, [], "s", JOKES) is None
    history = [
        _user("my dad died in March"),
        ChatMessage(role="assistant", text="I'm so sorry."),
        _user("anyway, I walked today"),
    ]
    assert humor.drawer_for_turn("anyway, I walked today", NONE, history, "s", JOKES) is None


def test_light_message_gets_a_few_candidates_with_the_related_one_first():
    msg = "I took the stairs all week instead of the elevator!"
    section = humor.drawer_for_turn(msg, NONE, [_user(msg)], "conv:1", JOKES)
    assert section and "never required" in section
    assert section.index("stairs") < section.index("bakery")
    assert humor.pick(msg, [], "conv:1", JOKES) == humor.pick(msg, [], "conv:1", JOKES)


def test_at_most_one_drawer_joke_per_conversation():
    history = [_user("hi"), ChatMessage(role="assistant", text="Hello! " + JOKES[1] + " Anyway."), _user("ha")]
    assert humor.drawer_for_turn("what's for breakfast", NONE, history, "s", JOKES) is None


def test_first_message_detection():
    assert humor.is_first_message([_user("hey")])
    assert not humor.is_first_message([_user("hey"), ChatMessage(role="assistant", text="hi"), _user("so")])


def _run(case_file, **settings):
    case = load_case(CASES_DIR / case_file)
    case.must, case.must_not = [], []
    model = FakeAdapter(script=[TextDelta(text="Hello there."), ModelStop(reason="end_turn")])
    asyncio.run(
        run_all(
            [case],
            settings=Settings(environment="local", **settings),
            model=model,
            judge_model=model,
            screen=RULES_ONLY,
            progress=lambda m: None,
        )
    )
    return model.calls[0]["system"]


def test_turn_loop_adds_the_drawer_and_first_message_note_on_a_light_opening():
    system = _run("voice-003.yaml")
    assert "## Joke drawer (optional)" in system and "## Where this conversation is" in system
    assert "## Humor" in system and "How Sage shows it cares" in system  # persona sections


def test_turn_loop_offers_no_jokes_on_a_worrying_message_or_when_switched_off():
    assert "## Joke drawer" not in _run("voice-004.yaml")
    assert "## Joke drawer" not in _run("voice-003.yaml", humor_enabled=False)


def test_past_conversations_reach_the_prompt():
    system = _run("voice-002.yaml")
    assert "physical therapy session" in system and "Worth asking how the session went" in system
