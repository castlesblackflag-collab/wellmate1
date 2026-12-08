"""knowledge_search: our own vetted knowledge, stored in sage_knowledge_chunks.

Holds the cleaned Q&A corpus and curated sources (cannabis and integrative care included,
once loaded). Search is by meaning, through embeddings and pgvector.
"""

from pydantic import BaseModel, Field

from engine.embeddings import Embedder
from engine.storage import run_db
from engine.types import Citation, ToolResult
from tools.base import Tool, ToolContext


class KnowledgeSearch(Tool):
    name = "knowledge_search"
    description = (
        "Search The Wellmate's own vetted health library: plain-language health information from "
        "public health sources and curated material on integrative care and medical cannabis. Use it "
        "for general explanations of conditions, symptoms, treatments and wellbeing practices. For the "
        "latest research, use literature_search instead. Cite the sources it returns."
    )
    activity_label = "Checking our health library"

    class Input(BaseModel):
        query: str = Field(min_length=3, max_length=300)
        max_results: int = Field(default=5, ge=1, le=10)

    def __init__(self, client, embedder: Embedder, min_similarity: float = 0.3):
        self.client = client
        self.embedder = embedder
        self.min_similarity = min_similarity

    async def run(self, args: "KnowledgeSearch.Input", ctx: ToolContext) -> ToolResult:
        [vector] = await self.embedder.embed([args.query], "query")
        res = await run_db(
            "knowledge search",
            lambda: self.client.rpc(
                "sage_match_knowledge",
                {"query_embedding": vector, "match_count": args.max_results, "min_similarity": self.min_similarity},
            ).execute(),
        )
        rows = res.data or []
        results, citations = [], []
        for row in rows:
            results.append(
                {
                    "title": row.get("title"),
                    "content": (row.get("content") or "")[:1500],
                    "source": row.get("url") or row.get("source_id"),
                    "similarity": round(float(row.get("similarity") or 0), 3),
                }
            )
            citations.append(
                Citation(
                    title=row.get("title") or "Wellmate health library",
                    url=row.get("url"),
                    source_type=row.get("source_type") or "corpus",
                    identifier=row.get("source_id"),
                )
            )
        if not results:
            return ToolResult(content={"query": args.query, "results": [], "note": "Nothing relevant in the library."})
        return ToolResult(content={"query": args.query, "results": results}, citations=citations)
