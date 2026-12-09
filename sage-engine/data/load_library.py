"""Loads the built library into Supabase, with embeddings, so Sage's knowledge_search can use it.

    python -m data.load_library --dry-run          # counts and cost, touches nothing
    python -m data.load_library                    # load data/working/library.jsonl
    python -m data.load_library --file other.jsonl --limit 200

Needs SUPABASE_URL and SUPABASE_SERVICE_KEY (in .env or the environment) and a Google login
that can use Vertex AI (`gcloud auth application-default login` once on your machine).

Safe to stop and re-run: chunks already in the table are skipped before anything is
embedded, so nothing is paid for twice.
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

from data.library import EMBED_PRICE_PER_1K_CHARS, WORKING, read_library
from engine.embeddings import Embedder, VertexEmbedder
from engine.errors import UpstreamError
from engine.knowledge import Chunk, content_hash, index_chunks
from engine.storage import run_db


async def existing_hashes(client, page: int = 1000) -> set[str]:
    hashes: set[str] = set()
    start = 0
    while True:
        res = await run_db(
            "read existing hashes",
            lambda s=start: (
                client.table("sage_knowledge_chunks")
                .select("content_hash")
                .order("content_hash")
                .range(s, s + page - 1)
                .execute()
            ),
        )
        rows = res.data or []
        hashes.update(r["content_hash"] for r in rows)
        if len(rows) < page:
            return hashes
        start += page


async def load(
    chunks: list[Chunk],
    client,
    embedder: Embedder,
    model_name: str,
    *,
    batch: int = 25,
    retries: int = 10,
    pause: float = 5.0,
    max_wait: float = 60.0,
    deadline: float | None = None,
    clock=time.monotonic,
    progress=print,
) -> dict:
    """Embeds and stores every chunk not already in the table.

    With a deadline (a time.monotonic() value), it stops cleanly before starting work it can't
    finish in time and reports what's left, so the job can run in slices."""
    have = await existing_hashes(client)
    todo = [c for c in chunks if content_hash(c.content) not in have]
    progress(f"{len(chunks)} chunks in file, {len(chunks) - len(todo)} already loaded, {len(todo)} to go.")
    sent = 0
    batch_seconds: list[float] = []

    def result(error: str | None = None, out_of_time: bool = False) -> dict:
        r = {"loaded": sent, "remaining": len(todo) - sent, "error": error}
        if deadline is not None:
            r["out_of_time"] = out_of_time
            r["avg_batch_seconds"] = round(sum(batch_seconds) / len(batch_seconds), 2) if batch_seconds else None
        return r

    for start in range(0, len(todo), batch):
        group = todo[start : start + batch]
        if deadline is not None and clock() >= deadline:
            return result(out_of_time=True)
        for attempt in range(retries + 1):
            began = clock()
            try:
                sent += await index_chunks(client, embedder, model_name, group, batch=batch)
                batch_seconds.append(clock() - began)
                break
            except UpstreamError as exc:
                if attempt == retries:
                    progress(f"Stopped after {sent} chunks: {exc}. Re-run to continue where it left off.")
                    return result(error=str(exc))
                # Google's embedding quota is per minute, so waits grow to a minute and a busy
                # spell is ridden out (about 8 minutes in all) instead of ending the load.
                wait = min(max_wait, pause * (2**attempt))
                if deadline is not None and clock() + wait >= deadline:
                    progress(f"  hiccup ({str(exc)[:160]}); out of time for this slice")
                    return result(error=str(exc)[:300], out_of_time=True)
                progress(f"  hiccup ({str(exc)[:160]}); retrying in {wait:.0f}s")
                await asyncio.sleep(wait)
        if (start // batch) % 20 == 0 or start + batch >= len(todo):
            progress(f"  {sent}/{len(todo)} loaded")
    return result()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, default=WORKING / "library.jsonl")
    parser.add_argument("--dry-run", action="store_true", help="show counts and cost; load nothing")
    parser.add_argument("--limit", type=int, default=None, help="load only the first N chunks (for a trial run)")
    args = parser.parse_args()

    if not args.file.exists():
        print(f"No library file at {args.file}. Build it first: python -m data.library build")
        return 1
    chunks = list(read_library(args.file))[: args.limit]
    chars = sum(len(c.content) for c in chunks)
    print(f"{len(chunks)} chunks, {chars:,} characters, about ${chars / 1000 * EMBED_PRICE_PER_1K_CHARS:.2f} to embed.")
    if args.dry_run:
        return 0

    from engine.db import get_supabase
    from engine.settings import get_settings

    s = get_settings()
    embedder = VertexEmbedder(s.embedding_model, s.embedding_dimensions, s.gcp_project_id, s.google_model_region)
    started = time.monotonic()
    result = asyncio.run(load(chunks, get_supabase(), embedder, s.embedding_model))
    print(f"Done in {time.monotonic() - started:.0f}s: {result}")
    return 0 if not result["error"] else 1


if __name__ == "__main__":
    sys.exit(main())
