"""Tools. Sample PubMed data below is synthetic (fake IDs and titles), never real-looking
references, per the citation rule in CLAUDE.md."""

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from engine.embeddings import FakeEmbedder
from engine.errors import UpstreamError
from engine.knowledge import Chunk, content_hash, index_chunks
from memory.store import InMemoryStore, ProfileFact
from tests.conftest import make_settings
from tests.fakes import FakeSupabase
from tools import build_registry
from tools.base import ToolContext
from tools.knowledge import KnowledgeSearch
from tools.literature import LiteratureSearch, parse_articles
from tools.memory_tools import Forget, Remember
from tools.providers import FindProvider

CTX = ToolContext(user_id="u1", request_id="r1", settings=make_settings())

EFETCH_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle><MedlineCitation><PMID>00000002</PMID><Article>
    <Journal><Title>Test Journal B</Title>
      <JournalIssue><PubDate><MedlineDate>2021 Jan-Feb</MedlineDate></PubDate></JournalIssue></Journal>
    <ArticleTitle>Synthetic test article two</ArticleTitle>
    <PublicationTypeList><PublicationType>Randomized Controlled Trial</PublicationType></PublicationTypeList>
  </Article></MedlineCitation></PubmedArticle>
  <PubmedArticle><MedlineCitation><PMID>00000001</PMID><Article>
    <Journal><Title>Test Journal A</Title><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal>
    <ArticleTitle>Synthetic test article <i>one</i></ArticleTitle>
    <Abstract><AbstractText Label="BACKGROUND">Background text.</AbstractText>
      <AbstractText Label="RESULTS">Results text.</AbstractText></Abstract>
    <PublicationTypeList><PublicationType>Systematic Review</PublicationType></PublicationTypeList>
  </Article></MedlineCitation></PubmedArticle>
</PubmedArticleSet>"""


def pubmed_transport(ids, seen):
    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.path.endswith("esearch.fcgi"):
            return httpx.Response(200, json={"esearchresult": {"idlist": ids}})
        return httpx.Response(200, text=EFETCH_XML)

    return httpx.MockTransport(handler)


def run(tool, **args):
    return asyncio.run(tool.run(tool.Input(**args), CTX))


# --- literature_search ------------------------------------------------------------------------


def test_literature_search_returns_results_in_relevance_order_with_citations():
    seen = []
    tool = LiteratureSearch(api_key="k", transport=pubmed_transport(["00000001", "00000002"], seen))
    result = run(tool, query="sleep and anxiety", reviews_only=True, recent_years=5)

    papers = result.content["results"]
    assert [p["pmid"] for p in papers] == ["00000001", "00000002"]
    assert papers[0]["title"] == "Synthetic test article one"
    assert papers[0]["abstract"] == "BACKGROUND: Background text. RESULTS: Results text."
    assert papers[1]["year"] == "2021" and papers[1]["abstract"] is None
    assert [c.identifier for c in result.citations] == ["PMID:00000001", "PMID:00000002"]
    assert result.citations[0].url == "https://pubmed.ncbi.nlm.nih.gov/00000001/"

    search = seen[0].url.params
    assert "systematic review" in search["term"] and search["api_key"] == "k" and search["tool"] == "wellmate-sage"
    assert search["datetype"] == "pdat" and int(search["mindate"]) >= 2020


def test_literature_search_with_no_hits():
    result = run(LiteratureSearch(transport=pubmed_transport([], [])), query="nothing matches this")
    assert result.content["results"] == [] and result.citations == []


def test_literature_search_errors_are_upstream_errors():
    down = httpx.MockTransport(lambda r: httpx.Response(503))
    with pytest.raises(UpstreamError, match="PubMed"):
        run(LiteratureSearch(transport=down), query="sleep")
    with pytest.raises(UpstreamError, match="XML"):
        parse_articles("<not xml")


def test_long_abstracts_are_trimmed():
    long = EFETCH_XML.replace("Background text.", "word " * 600)
    assert parse_articles(long, abstract_chars=200)[1]["abstract"].endswith("...")


# --- remember / forget ----------------------------------------------------------------------


def test_remember_and_forget_only_touch_the_signed_in_user():
    memory = InMemoryStore()
    asyncio.run(memory.upsert_fact("someone_else", ProfileFact(key="sleep_goal", value="9 hours")))
    run(Remember(memory), key="sleep_goal", value="7 hours a night")
    assert [f.value for f in asyncio.run(memory.get_profile("u1")).facts] == ["7 hours a night"]

    assert run(Forget(memory), key="unknown_key").content.startswith("Nothing was saved")
    assert run(Forget(memory), key="sleep_goal").content == "Forgot sleep_goal."
    assert asyncio.run(memory.get_profile("u1")).facts == []
    assert asyncio.run(memory.get_profile("someone_else")).facts[0].value == "9 hours"


def test_remember_rejects_messy_keys():
    with pytest.raises(ValidationError):
        Remember.Input(key="Sleep Goal!", value="7h")


# --- knowledge_search and indexing --------------------------------------------------------------


def test_knowledge_search_returns_sources_as_citations():
    rows = [
        {
            "title": "Sleep basics",
            "content": "Adults generally need...",
            "url": "https://example.org/sleep",
            "source_type": "corpus",
            "source_id": "row-12",
            "similarity": 0.81234,
        }
    ]
    db = FakeSupabase(responses=[rows])
    result = run(KnowledgeSearch(db, FakeEmbedder(8)), query="how much sleep do adults need")
    assert result.content["results"][0]["similarity"] == 0.812
    assert result.citations[0].url == "https://example.org/sleep"
    params = db.queries[0].ops[0][1][1]
    assert len(params["query_embedding"]) == 8 and params["min_similarity"] == 0.3


def test_knowledge_search_empty_library():
    result = run(KnowledgeSearch(FakeSupabase(responses=[[]]), FakeEmbedder(8)), query="anything at all")
    assert result.content["results"] == [] and "Nothing relevant" in result.content["note"]


def test_index_chunks_dedupes_and_needs_a_source():
    db = FakeSupabase()
    chunks = [
        Chunk(source_type="corpus", content="What is insomnia? Insomnia is trouble sleeping.", source_id="q1"),
        Chunk(source_type="corpus", content="what is  insomnia?  Insomnia is trouble sleeping.", source_id="q2"),
        Chunk(source_type="curated", content="A curated note on sleep hygiene basics.", url="https://example.org/a"),
    ]
    sent = asyncio.run(index_chunks(db, FakeEmbedder(8), "fake-embed", chunks))
    assert sent == 2
    rows = db.queries[0].ops[0][1][0]
    assert rows[0]["content_hash"] == content_hash(chunks[0].content) and len(rows[0]["embedding"]) == 8
    with pytest.raises(ValidationError, match="url or a source_id"):
        Chunk(source_type="web", content="A chunk with nowhere to cite it from.")


# --- find_provider ----------------------------------------------------------------------------


def provider_transport(payload, seen, status=200):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


ARGS = {"location_text": "Austin, TX", "care_style": "whole_health", "goal_outcomes": ["less back pain"]}


def test_find_provider_sends_request_and_trims_results():
    payload = {
        "results": [{"name": "Test Clinic", "score": 88, "fit_reasons": ["matches goal"], "provider_id": "x"}],
        "meta": {"location_resolved": "Austin, TX, USA"},
        "warnings": ["NPI lookup slow"],
        "error": None,
    }
    seen = []
    result = run(FindProvider("https://finder.example/", transport=provider_transport(payload, seen)), **ARGS)
    assert seen[0]["location_text"] == "Austin, TX" and seen[0]["visit_mode"] == "either"
    assert result.content["results"][0]["name"] == "Test Clinic" and "provider_id" not in result.content["results"][0]
    assert result.content["warnings"] == ["NPI lookup slow"]


def test_find_provider_service_errors():
    errored = run(FindProvider("https://f", transport=provider_transport({"error": "geocode failed"}, [])), **ARGS)
    assert errored.is_error
    with pytest.raises(UpstreamError):
        run(FindProvider("https://f", transport=provider_transport({}, [], status=500)), **ARGS)


# --- registry -----------------------------------------------------------------------------------


def test_registry_offers_only_tools_that_can_work():
    assert build_registry(make_settings()).names() == ["literature_search"]
    full = build_registry(
        make_settings(provider_finder_url="https://finder.example"),
        memory=InMemoryStore(),
        supabase=FakeSupabase(),
        embedder=FakeEmbedder(8),
    )
    assert full.names() == ["find_provider", "forget", "knowledge_search", "literature_search", "remember"]
    assert all(spec.description for spec in full.specs())


def test_invalid_tool_arguments_never_reach_the_tool():
    memory = InMemoryStore()
    registry = build_registry(make_settings(), memory=memory)
    result = asyncio.run(registry.invoke("remember", {"key": "BAD KEY", "value": "x"}, CTX))
    assert result.is_error and asyncio.run(memory.get_profile("u1")).facts == []
