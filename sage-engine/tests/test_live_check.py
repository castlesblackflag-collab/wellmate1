import asyncio

from engine.model_adapter import FakeAdapter
from engine.types import ModelStop, TextDelta, Usage
from scripts.live_check import SAGE_TABLES, check_model, check_supabase, report, run
from tests.conftest import make_settings
from tests.fakes import FakeSupabase


def test_supabase_checks_pass_when_everything_exists():
    results = check_supabase(FakeSupabase(), 768)
    assert len(results) == len(SAGE_TABLES) + 2
    assert all(r.status == "PASS" for r in results)


def test_missing_table_is_reported_with_a_hint():
    class MissingTables(FakeSupabase):
        def table(self, name):
            if name == "sage_turn_logs":
                raise RuntimeError('relation "sage_turn_logs" does not exist')
            return super().table(name)

    results = {r.name: r for r in check_supabase(MissingTables(), 768)}
    assert results["table sage_turn_logs"].status == "FAIL"
    assert "migrations" in results["table sage_turn_logs"].detail


def test_model_check_reports_reply_and_tokens():
    ok = FakeAdapter(
        script=[TextDelta(text="ready"), ModelStop(reason="end_turn", usage=Usage(input_tokens=12, output_tokens=1))]
    )
    result = asyncio.run(check_model("chat", ok))
    assert result.status == "PASS" and "ready" in result.detail and "12 in" in result.detail

    broken = FakeAdapter(script=[PermissionError("model not enabled")])
    assert asyncio.run(check_model("chat", broken)).status == "FAIL"


def test_run_without_supabase_or_models_and_report_never_shows_secrets():
    s = make_settings(supabase_service_key="sk-super-secret")
    results = asyncio.run(run(s, models=False, supabase_client=FakeSupabase()))
    text = report(results)
    assert "sk-super-secret" not in text
    assert "SKIP" in text
