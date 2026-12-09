"""Loads the knowledge library from inside the deployed service, a slice at a time.

Cloud Scheduler calls POST /internal/jobs/load-library every 10 minutes. Each call embeds and
stores passages until its time budget runs out, then returns what's left. Passages already in
Supabase are skipped, so calls never pay twice and it doesn't matter if one is cut short. Once
everything is in, calls return "complete" after one quick count.

The library file is baked into the deployed image by deploy/cloud_shell_deploy.sh (it isn't in
git). Without the file, calls return "no_library_file" and do nothing.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from data.library import read_library
from data.load_library import load
from engine.embeddings import Embedder
from engine.knowledge import Chunk, content_hash
from engine.storage import run_db

log = logging.getLogger("sage.library_job")

_cache: dict[str, list[Chunk]] = {}


def library_chunks(path: Path) -> list[Chunk]:
    """The file's chunks, read once per container."""
    key = str(path)
    if key not in _cache:
        _cache[key] = list(read_library(path))
    return _cache[key]


async def count_loaded(client) -> int:
    res = await run_db(
        "count knowledge chunks",
        lambda: client.table("sage_knowledge_chunks").select("id", count="exact").limit(1).execute(),
    )
    return int(res.count or 0)


async def load_library_slice(
    *, path: Path, client, embedder: Embedder, model_name: str, budget_seconds: float, clock=time.monotonic
) -> dict:
    if not path.exists():
        return {"status": "no_library_file", "path": str(path)}
    chunks = library_chunks(path)
    target = len({content_hash(c.content) for c in chunks})
    have = await count_loaded(client)
    if have >= target:
        return {"status": "complete", "passages": have}
    started = clock()
    result = await load(
        chunks,
        client,
        embedder,
        model_name,
        deadline=started + budget_seconds,
        clock=clock,
        progress=lambda msg: log.info(msg),
    )
    status = "complete" if result["remaining"] == 0 and not result["error"] else "in_progress"
    out = {"status": status, "target": target, "seconds": round(clock() - started, 1), **result}
    log.info("load_library_slice finished", extra={k: v for k, v in out.items() if k != "error"})
    if result["error"]:
        log.warning("load_library_slice hiccup", extra={"error": result["error"][:300]})
    return out
