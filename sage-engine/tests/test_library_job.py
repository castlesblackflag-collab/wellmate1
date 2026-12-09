import asyncio
import gzip
from types import SimpleNamespace

from engine import job_auth
from engine.embeddings import FakeEmbedder
from engine.errors import UpstreamError
from engine.knowledge import content_hash
from engine.library_job import _cache, load_library_slice
from tests.test_library import _chunks


class TableFake:
    """Just enough of the Supabase client for the loader: count, paged hash reads, upsert."""

    def __init__(self):
        self.rows: dict[str, dict] = {}

    def table(self, name):
        return _Q(self)


class _Q:
    def __init__(self, db):
        self.db, self.mode, self.rng, self.payload = db, None, None, None

    def select(self, cols, count=None):
        self.mode = "count" if count else "hashes"
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a):
        return self

    def range(self, a, b):
        self.rng = (a, b)
        return self

    def upsert(self, rows, **k):
        self.mode, self.payload = "upsert", rows
        return self

    def execute(self):
        if self.mode == "count":
            return SimpleNamespace(data=[], count=len(self.db.rows))
        if self.mode == "hashes":
            hs = sorted(self.db.rows)[self.rng[0] : self.rng[1] + 1]
            return SimpleNamespace(data=[{"content_hash": h} for h in hs])
        for r in self.payload:
            self.db.rows.setdefault(r["content_hash"], r)
        return SimpleNamespace(data=[])


class Clock:
    """Each embed call advances time by `step` seconds."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class SlowEmbedder(FakeEmbedder):
    def __init__(self, clock, step):
        super().__init__(8)
        self.clock, self.step = clock, step

    async def embed(self, texts, task):
        self.clock.t += self.step
        return await super().embed(texts, task)


def _write(tmp_path, chunks):
    _cache.clear()
    p = tmp_path / "library.jsonl.gz"
    with gzip.open(p, "wt", encoding="utf-8") as f:
        for c in chunks:
            f.write(c.model_dump_json() + "\n")
    return p


def test_no_file_does_nothing(tmp_path):
    out = asyncio.run(
        load_library_slice(
            path=tmp_path / "missing.gz",
            client=TableFake(),
            embedder=FakeEmbedder(8),
            model_name="f",
            budget_seconds=10,
        )
    )
    assert out["status"] == "no_library_file"


def test_slices_until_complete_then_stays_complete(tmp_path):
    chunks = _chunks(120)  # 5 batches of 25
    path = _write(tmp_path, chunks)
    db, clock = TableFake(), Clock()
    run = lambda: asyncio.run(  # noqa: E731
        load_library_slice(
            path=path, client=db, embedder=SlowEmbedder(clock, 10), model_name="f", budget_seconds=25, clock=clock
        )
    )
    first = run()
    # 25s budget, 10s per batch: batches start at 0, 10 and 20, then time is up.
    assert first["status"] == "in_progress" and first["loaded"] == 75 and first["out_of_time"]
    assert first["avg_batch_seconds"] == 10 and first["target"] == 120
    second = run()
    assert second["status"] == "complete" and second["loaded"] == 45 and len(db.rows) == 120
    assert run() == {"status": "complete", "passages": 120}
    assert set(db.rows) == {content_hash(c.content) for c in chunks}


def test_quota_spell_ends_the_slice_without_losing_anything(tmp_path):
    path = _write(tmp_path, _chunks(30))
    db, clock = TableFake(), Clock()

    class Quota(FakeEmbedder):
        async def embed(self, texts, task):
            raise UpstreamError("429 RESOURCE_EXHAUSTED")

    out = asyncio.run(
        load_library_slice(path=path, client=db, embedder=Quota(8), model_name="f", budget_seconds=3, clock=clock)
    )
    assert out["status"] == "in_progress" and out["loaded"] == 0 and "429" in out["error"] and out["out_of_time"]
    assert db.rows == {}


def test_endpoint_needs_a_valid_caller_and_runs_a_slice(client_factory, monkeypatch, tmp_path):
    from tests.test_chat_api import JOB_SETTINGS

    path = _write(tmp_path, _chunks(3))
    client = client_factory(
        **JOB_SETTINGS, library_file=str(path), supabase_url="https://x.supabase.co", supabase_service_key="k"
    )
    assert client.post("/internal/jobs/load-library").status_code == 401

    monkeypatch.setattr(
        job_auth,
        "verify_google_token",
        lambda t, a: {"email": JOB_SETTINGS["job_invoker_email"], "email_verified": True},
    )
    db = TableFake()
    monkeypatch.setattr("engine.db.get_supabase", lambda: db)
    monkeypatch.setattr("engine.embeddings.VertexEmbedder", lambda *a, **k: FakeEmbedder(8))
    r = client.post("/internal/jobs/load-library", headers={"Authorization": "Bearer x"})
    assert r.status_code == 200 and r.json()["status"] == "complete" and len(db.rows) == 3
