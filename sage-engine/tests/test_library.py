"""The knowledge library pipeline. Fixture rows are synthetic."""

import asyncio
import json

import pandas as pd
import pytest

from data.library import SOURCES, build, clean_question, document_chunks, qa_chunks, read_library, split_text
from data.load_library import load
from engine.embeddings import FakeEmbedder
from engine.errors import UpstreamError
from engine.knowledge import content_hash
from tests.fakes import FakeSupabase

BASE = {"source_type": "corpus", "url": "https://example.org", "metadata": {"publisher": "Test Publisher"}}
LONG = " ".join(f"Sentence number {i} explains a little more about the condition." for i in range(80))


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("What is (are) Psoriasis ?", "What is Psoriasis?"),
        ("Who is at risk for Neuroblastoma? ?", "Who is at risk for Neuroblastoma?"),
        ("what is whole health", "What is whole health?"),
        ("How Is Psychotic Depression Different?|", "How Is Psychotic Depression Different?"),
    ],
)
def test_questions_are_tidied(raw, clean):
    assert clean_question(raw) == clean


def test_split_text_respects_the_limit_and_folds_in_short_tails():
    pieces = split_text(LONG, 500)
    assert len(pieces) > 1 and all(len(p) <= 600 for p in pieces)
    assert " ".join(pieces) == LONG
    assert len(pieces[-1]) >= 300 or len(pieces) == 1
    assert split_text("x" * 1200, 500)[0] == "x" * 500  # one giant "sentence" is cut hard


def test_qa_chunks_split_long_answers_and_label_parts():
    chunks = qa_chunks("What is a test condition ?", LONG, source_id="t/1", base=BASE, max_chars=800)
    assert len(chunks) > 1
    assert chunks[0].source_id == "t/1#1" and chunks[0].metadata["part"] == f"1/{len(chunks)}"
    assert all(c.content.startswith("What is a test condition?\n\n") for c in chunks)


@pytest.mark.parametrize(
    "answer",
    [
        "These resources address the diagnosis or management of X: - Clinic A - Registry B - Manual C",
        "These resources from MedlinePlus offer information about the diagnosis and management of X: -",
        "Is test syndrome inherited?",
        "short",
    ],
)
def test_answers_without_information_are_dropped(answer):
    assert qa_chunks("What are the treatments for X?", answer, source_id="t/2", base=BASE) == []


def test_document_chunks_keep_titles_and_parts():
    text = "# Sleep\n\nParagraph one about sleep hygiene.\n\n# Stress\n\nParagraph two about stress and breathing."
    chunks = document_chunks("Sleep and stress guide", text, source_id="doc/guide.md", base=BASE)
    assert chunks and all(c.content.startswith("Sleep and stress guide\n\n") for c in chunks)


def _fixture_raw(tmp_path):
    med = tmp_path / "medquad"
    med.mkdir()
    pd.DataFrame(
        {
            "Question": [
                "What is (are) Test Disease ?",
                "What is (are) Test Disease ?",
                "What are the treatments for Y ?",
            ],
            "Answer": [
                "Test Disease is a synthetic condition used only in these tests, described here at some length.",
                "Test Disease is a synthetic condition used only in these tests, described here at some length.",
                "These resources address the diagnosis or management of Y: - A - B",
            ],
            "topic": ["cancer"] * 3,
            "split": ["train"] * 3,
        }
    ).to_csv(med / "CancerQA.csv", index=False)
    pd.DataFrame(
        {
            "qtype": ["information"],
            "Question": ["What is (are) Test Disease ?"],
            "Answer": [
                "Test Disease is a synthetic condition used only in these tests, described here at some length."
            ],
        }
    ).to_csv(med / "medical_QA_AI_train.csv", index=False)
    well = tmp_path / "wellmate"
    well.mkdir()
    pd.DataFrame(
        {"Question": ["What is whole health"], "Answer": ["A synthetic test answer about whole health and wellbeing."]}
    ).to_excel(well / "Full_Foundations_of_Whole_Health_Q_A.xlsx", index=False)
    return tmp_path


def test_build_credits_publishers_dedupes_and_explains_exclusions(tmp_path):
    out = tmp_path / "out" / "library.jsonl"
    report = build(raw=_fixture_raw(tmp_path), out=out)
    chunks = list(read_library(out))

    assert report["chunks"] == 2 and report["duplicates_skipped"] == 1
    nci = next(c for c in chunks if c.metadata["source"] == "medquad")
    assert nci.metadata["publisher"] == "National Cancer Institute" and nci.url == "https://www.cancer.gov"
    assert nci.metadata["question_type"] == "information" and nci.metadata["collected"] == "2017"
    wm = next(c for c in chunks if c.metadata["source"] == "wellmate-foundations")
    assert wm.source_type == "curated" and wm.metadata["publisher"].startswith("The Wellmate")
    assert all(c.url or c.source_id for c in chunks)
    excluded = {e["source"] for e in report["excluded"]}
    assert {"qa-40k", "nhs-qa-500", "mental-health-qa", "disease-symptom-tables"} <= excluded
    assert all(e["why"] for e in report["excluded"])


def test_every_included_source_names_who_gets_credit():
    for s in SOURCES:
        if s.include and s.key != "medquad":  # MedQuAD credits each file's institute
            assert s.publisher, s.key


# --- loading ---------------------------------------------------------------------------------


def _chunks(n):
    return [
        qa_chunks(
            f"What is synthetic condition {i}?",
            f"Synthetic condition {i} is a made-up test entry.",
            source_id=f"t/{i}",
            base=BASE,
        )[0]
        for i in range(n)
    ]


def test_load_skips_what_is_already_there():
    chunks = _chunks(3)
    db = FakeSupabase(responses=[[{"content_hash": content_hash(chunks[0].content)}]])
    result = asyncio.run(load(chunks, db, FakeEmbedder(8), "fake", progress=lambda *_: None))
    assert result == {"loaded": 2, "remaining": 0, "error": None}
    upserted = [q for q in db.queries if q.ops and q.ops[0][0] == "upsert"]
    assert len(upserted[0].ops[0][1][0]) == 2


def test_load_retries_then_reports_where_it_stopped():
    class Flaky(FakeEmbedder):
        def __init__(self, failures):
            super().__init__(8)
            self.failures = failures

        async def embed(self, texts, task):
            if self.failures:
                self.failures -= 1
                raise UpstreamError("429 quota")
            return await super().embed(texts, task)

    ok = asyncio.run(load(_chunks(2), FakeSupabase(), Flaky(1), "fake", pause=0, progress=lambda *_: None))
    assert ok["loaded"] == 2
    stuck = asyncio.run(
        load(_chunks(2), FakeSupabase(), Flaky(99), "fake", retries=2, pause=0, progress=lambda *_: None)
    )
    assert stuck["loaded"] == 0 and stuck["remaining"] == 2 and "429" in stuck["error"]


def test_compressed_library_reads_the_same(tmp_path):
    import gzip

    out = tmp_path / "lib.jsonl"
    build(raw=_fixture_raw(tmp_path), out=out)
    gz = tmp_path / "lib.jsonl.gz"
    gz.write_bytes(gzip.compress(out.read_bytes()))
    assert [c.content for c in read_library(gz)] == [c.content for c in read_library(out)]


def test_library_lines_are_valid_json(tmp_path):
    out = tmp_path / "lib.jsonl"
    build(raw=_fixture_raw(tmp_path), out=out)
    for line in out.read_text().splitlines():
        assert json.loads(line)["content"]


def test_load_rides_out_a_long_quota_spell(monkeypatch):
    """Eight failures in a row (a per-minute quota) must not end the load, and waits cap at a minute."""

    class Flaky(FakeEmbedder):
        def __init__(self):
            super().__init__(8)
            self.failures = 8

        async def embed(self, texts, task):
            if self.failures:
                self.failures -= 1
                raise UpstreamError("429 RESOURCE_EXHAUSTED")
            return await super().embed(texts, task)

    waits = []

    async def fake_sleep(s):
        waits.append(s)

    import data.load_library as ll

    monkeypatch.setattr(ll.asyncio, "sleep", fake_sleep)
    result = asyncio.run(load(_chunks(2), FakeSupabase(), Flaky(), "fake", progress=lambda *_: None))
    assert result["loaded"] == 2 and result["error"] is None
    assert waits == [5, 10, 20, 40, 60, 60, 60, 60]
