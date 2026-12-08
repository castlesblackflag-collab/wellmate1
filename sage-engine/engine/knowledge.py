"""Putting knowledge into sage_knowledge_chunks, and finding it again.

`index_chunks` is the one way content goes in: it computes a content hash (the table rejects
duplicates on it), embeds in batches and upserts. Corpus cleanup scripts in data/ hand it
cleaned rows; nothing else writes to the table.

Every chunk needs a real, checkable source (a URL or an identifier like a PMID). Rows without
one are refused, so Sage can never cite something nobody can look up.
"""

import hashlib
import re
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from engine.embeddings import Embedder
from engine.storage import run_db

SourceType = Literal["corpus", "pubmed", "curated", "web"]


class Chunk(BaseModel):
    source_type: SourceType
    content: str = Field(min_length=20)
    title: str | None = None
    url: str | None = None
    source_id: str | None = None  # e.g. PMID, DOI, corpus row ID
    metadata: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _needs_a_source(self) -> "Chunk":
        if not (self.url or self.source_id):
            raise ValueError("every chunk needs a url or a source_id so it can be cited")
        return self


def content_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text).strip().lower()
    return hashlib.sha256(normalized.encode()).hexdigest()


async def index_chunks(client, embedder: Embedder, model_name: str, chunks: Sequence[Chunk], batch: int = 50) -> int:
    """Embeds and stores chunks; duplicates (same normalized content) are skipped. Returns the
    number of rows sent."""
    seen, unique = set(), []
    for chunk in chunks:
        h = content_hash(chunk.content)
        if h not in seen:
            seen.add(h)
            unique.append((h, chunk))

    sent = 0
    for start in range(0, len(unique), batch):
        group = unique[start : start + batch]
        vectors = await embedder.embed([c.content for _, c in group], "document")
        rows = [
            {
                "source_type": c.source_type,
                "source_id": c.source_id,
                "title": c.title,
                "url": c.url,
                "content": c.content,
                "content_hash": h,
                "metadata": c.metadata,
                "embedding": vec,
                "embedding_model": model_name,
            }
            for (h, c), vec in zip(group, vectors, strict=True)
        ]
        await run_db(
            "index knowledge",
            lambda rows=rows: (
                client.table("sage_knowledge_chunks")
                .upsert(rows, on_conflict="content_hash", ignore_duplicates=True)
                .execute()
            ),
        )
        sent += len(rows)
    return sent
