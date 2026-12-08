# Tools

Each tool is one file with one class that subclasses `Tool` from `base.py`:

```python
class LiteratureSearch(Tool):
    name = "literature_search"
    description = "Search PubMed for studies. Use when the user asks what the research says."

    class Input(BaseModel):
        query: str = Field(min_length=3, max_length=300)
        max_results: int = Field(default=5, ge=1, le=10)

    async def run(self, args, ctx):
        ...
        return ToolResult(content=..., citations=[...])
```

The description matters more than it looks. It's how Sage decides when to reach for the
tool, so write it the way you'd explain it to a new teammate.

Once it's written, add it to `build_registry()` in `tools/__init__.py`, and Sage can use it
on the next deploy. `activity_label` is the short status the app shows while it runs
("Searching PubMed").

A few things every tool should do:

- Scope every read and write to `ctx.user_id`.
- Set `writes_user_data = True` if the tool changes anything about the user.
- Return sources in `citations` whenever the content came from somewhere checkable.
- Raise or return `is_error=True` on failure, never return empty results that hide a problem.
- Come with a test in `tests/`.

## Tools

| Tool | What it does | Status |
|---|---|---|
| `literature_search` | PubMed search; returns abstracts with PMIDs as citations | Built. Always offered (no key needed; `NCBI_API_KEY` raises the rate limit). Not yet called live |
| `remember` / `forget` | Save or remove a fact or preference about the signed-in person | Built |
| `knowledge_search` | Our own library in `sage_knowledge_chunks` (pgvector) | Built; returns nothing until the cleaned corpus is loaded with `engine/knowledge.py` `index_chunks` |
| `find_provider` | Calls the Provider Finder service (`app/`) | Built; offered only when `PROVIDER_FINDER_URL` points at a running deployment |
| `web_search` | Current information from trusted sites | Not started (provider not chosen) |
| `goals` | Read and update goals and reflections | Not started (needs the existing Supabase goals schema) |
| `agewell_snapshot` | Trends, recent logs, minutes earned (read only) | Not started (WS4) |

A tool only shows up for Sage when what it needs is configured (see `build_registry` in
`tools/__init__.py`), so Sage is never offered a tool that can't work.

## Loading the knowledge library

`engine/knowledge.py` has `Chunk` and `index_chunks(client, embedder, model_name, chunks)`.
A cleanup script in `data/` builds `Chunk`s (each needs a `url` or `source_id` so it can be
cited), and `index_chunks` embeds them, skips duplicates by content hash and stores them.
