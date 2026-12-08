"""Live check: is everything Sage depends on set up and reachable?

Run from the sage-engine folder (or ask Claude Code to run it):

    python -m scripts.live_check            # everything
    python -m scripts.live_check --no-models  # skip the paid model calls

It reads settings the same way the engine does (.env locally, environment variables on
Cloud Run). Database checks are read-only. Each model check is one tiny request costing a
fraction of a cent. Nothing secret is ever printed. Exits with 1 if anything failed.
"""

import argparse
import asyncio
import sys
from dataclasses import dataclass

from engine.embeddings import Embedder, VertexEmbedder
from engine.model_adapter import ModelAdapter, get_adapter
from engine.settings import Settings, get_settings
from engine.types import ChatMessage, ModelStop, TextDelta

SAGE_TABLES = [
    "sage_conversations",
    "sage_messages",
    "sage_user_profiles",
    "sage_session_summaries",
    "sage_knowledge_chunks",
    "sage_turn_logs",
    "sage_eval_runs",
]


@dataclass
class Check:
    name: str
    status: str  # PASS, FAIL or SKIP
    detail: str


def _err(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {str(exc)[:160]}"
    if "DefaultCredentialsError" in text or "default credentials" in text.lower():
        text = "no Google login found on this machine (run: gcloud auth application-default login)"
    elif "PermissionDenied" in text or "403" in text:
        text += " (check the service account roles and that the model is enabled)"
    return text


def check_settings(s: Settings) -> list[Check]:
    return [
        Check("environment", "PASS", s.environment),
        Check("gcp project", "PASS", s.gcp_project_id),
        Check("chat model", "PASS", f"{s.chat_provider}:{s.chat_model} in {s.region_for(s.chat_provider)}"),
        Check(
            "background model",
            "PASS",
            f"{s.background_provider}:{s.background_model} in {s.region_for(s.background_provider)}",
        ),
        Check(
            "supabase settings",
            "PASS" if s.supabase_configured else "FAIL",
            "URL and service key present" if s.supabase_configured else "SUPABASE_URL / SUPABASE_SERVICE_KEY not set",
        ),
    ]


def check_supabase(client, dimensions: int) -> list[Check]:
    out = []
    for table in SAGE_TABLES:
        try:
            client.table(table).select("*").limit(1).execute()
            out.append(Check(f"table {table}", "PASS", "exists and readable"))
        except Exception as exc:
            out.append(Check(f"table {table}", "FAIL", _err(exc) + " (have the migrations run?)"))
    try:
        client.table("sage_conversations").select("summarized_at").limit(1).execute()
        out.append(Check("second migration", "PASS", "summarized_at column present"))
    except Exception as exc:
        out.append(Check("second migration", "FAIL", _err(exc)))
    try:
        res = client.rpc("sage_match_knowledge", {"query_embedding": [0.0] * dimensions, "match_count": 1}).execute()
        out.append(Check("knowledge search function", "PASS", f"callable, {len(res.data or [])} match(es)"))
    except Exception as exc:
        out.append(Check("knowledge search function", "FAIL", _err(exc)))
    return out


async def check_model(label: str, adapter: ModelAdapter) -> Check:
    text, usage = [], None
    try:
        async for event in adapter.stream(
            system="You are a connection test. Reply with exactly one word: ready",
            messages=[ChatMessage(role="user", text="Are you there?")],
            max_tokens=10,
        ):
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, ModelStop):
                usage = event.usage
    except Exception as exc:
        return Check(label, "FAIL", _err(exc))
    reply = "".join(text).strip()
    tokens = f"{usage.input_tokens} in / {usage.output_tokens} out tokens" if usage else "no usage reported"
    if not reply:
        return Check(label, "FAIL", f"connected but got an empty reply ({tokens})")
    return Check(label, "PASS", f'replied "{reply[:40]}" ({tokens})')


async def check_embeddings(embedder: Embedder) -> Check:
    try:
        vectors = await embedder.embed(["sleep and stress"], "query")
        return Check("embeddings", "PASS", f"{len(vectors[0])} dimensions")
    except Exception as exc:
        return Check("embeddings", "FAIL", _err(exc))


async def run(s: Settings, *, models: bool = True, supabase_client=None) -> list[Check]:
    results = check_settings(s)

    if s.supabase_configured:
        if supabase_client is None:
            from engine.db import get_supabase

            try:
                supabase_client = get_supabase()
            except Exception as exc:
                results.append(Check("supabase connection", "FAIL", _err(exc)))
        if supabase_client is not None:
            results += check_supabase(supabase_client, s.embedding_dimensions)
    else:
        results.append(Check("supabase tables", "SKIP", "Supabase not configured"))

    if models:
        for label, provider, model in [
            ("chat model call", s.chat_provider, s.chat_model),
            ("background model call", s.background_provider, s.background_model),
        ]:
            adapter = get_adapter(provider, model, s.region_for(provider), s.gcp_project_id)
            results.append(await check_model(label, adapter))
        results.append(
            await check_embeddings(
                VertexEmbedder(s.embedding_model, s.embedding_dimensions, s.gcp_project_id, s.google_model_region)
            )
        )
    else:
        results.append(Check("model calls", "SKIP", "--no-models"))
    return results


def report(results: list[Check]) -> str:
    width = max(len(r.name) for r in results)
    lines = [f"  {r.status:<4}  {r.name:<{width}}  {r.detail}" for r in results]
    failed = sum(r.status == "FAIL" for r in results)
    lines.append("")
    lines.append("All good." if not failed else f"{failed} check(s) failed.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-models", action="store_true", help="skip the model and embedding calls")
    args = parser.parse_args()
    results = asyncio.run(run(get_settings(), models=not args.no_models))
    print("Sage live check\n")
    print(report(results))
    return 1 if any(r.status == "FAIL" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
