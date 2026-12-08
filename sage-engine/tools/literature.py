"""literature_search: PubMed, through NCBI's free E-utilities API.

Two calls: esearch finds the most relevant PMIDs, efetch returns titles, journals, years,
publication types and abstracts. Every result comes back with its PMID as a citation, so
Sage can only cite papers it actually retrieved.

No key is needed. With NCBI_API_KEY set, NCBI allows 10 requests a second instead of 3.
"""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, Field

from engine.errors import UpstreamError
from engine.types import Citation, ToolResult
from tools.base import Tool, ToolContext

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
TOOL_NAME = "wellmate-sage"
REVIEW_FILTER = '("systematic review"[pt] OR "meta-analysis"[pt] OR "review"[pt])'


def _text(node) -> str:
    return "".join(node.itertext()).strip() if node is not None else ""


def parse_articles(xml_text: str, abstract_chars: int = 1500) -> list[dict]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise UpstreamError(f"PubMed returned unreadable XML: {exc}") from exc
    articles = []
    for item in root.findall(".//PubmedArticle"):
        citation = item.find("MedlineCitation")
        if citation is None:
            continue
        pmid = _text(citation.find("PMID"))
        article = citation.find("Article")
        if not pmid or article is None:
            continue
        parts = []
        for node in article.findall("Abstract/AbstractText"):
            label = node.get("Label")
            body = _text(node)
            if body:
                parts.append(f"{label}: {body}" if label else body)
        abstract = " ".join(parts)
        if len(abstract) > abstract_chars:
            abstract = abstract[:abstract_chars].rsplit(" ", 1)[0] + " ..."
        year = (
            _text(article.find("Journal/JournalIssue/PubDate/Year"))
            or _text(article.find("Journal/JournalIssue/PubDate/MedlineDate"))[:4]
        )
        articles.append(
            {
                "pmid": pmid,
                "title": _text(article.find("ArticleTitle")),
                "journal": _text(article.find("Journal/Title")),
                "year": year or None,
                "publication_types": [_text(p) for p in article.findall("PublicationTypeList/PublicationType")],
                "abstract": abstract or None,
            }
        )
    return articles


class LiteratureSearch(Tool):
    name = "literature_search"
    description = (
        "Search PubMed for published medical and health research. Use it when the person asks what "
        "the research says, when a claim needs current evidence, or for topics like medical cannabis, "
        "integrative care and lifestyle medicine where general knowledge may be out of date. Returns "
        "titles, journals, years, study types and abstracts with PMIDs. Cite only what it returns, say "
        "how strong the evidence is (a single small study is not a consensus), and prefer reviews and "
        "meta-analyses when they exist. Write queries the way a researcher would, in English."
    )
    activity_label = "Searching the research"

    class Input(BaseModel):
        query: str = Field(min_length=3, max_length=300, description="PubMed search query, in English")
        max_results: int = Field(default=5, ge=1, le=8)
        reviews_only: bool = Field(default=False, description="Only systematic reviews, meta-analyses and reviews")
        recent_years: int | None = Field(
            default=None, ge=1, le=30, description="Only papers published in the last N years"
        )

    def __init__(self, api_key: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.api_key = api_key
        self.transport = transport

    def _params(self, **extra) -> dict:
        params = {"db": "pubmed", "tool": TOOL_NAME, **extra}
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    async def run(self, args: "LiteratureSearch.Input", ctx: ToolContext) -> ToolResult:
        term = args.query
        if args.reviews_only:
            term = f"({term}) AND {REVIEW_FILTER}"
        search = self._params(term=term, retmax=args.max_results, retmode="json", sort="relevance")
        if args.recent_years:
            search.update(datetype="pdat", mindate=datetime.now(UTC).year - args.recent_years, maxdate=3000)

        try:
            async with httpx.AsyncClient(timeout=15, transport=self.transport) as client:
                r = await client.get(f"{EUTILS}/esearch.fcgi", params=search)
                r.raise_for_status()
                ids = r.json().get("esearchresult", {}).get("idlist", [])
                if not ids:
                    return ToolResult(content={"query": args.query, "results": [], "note": "No PubMed results."})
                r = await client.get(f"{EUTILS}/efetch.fcgi", params=self._params(id=",".join(ids), retmode="xml"))
                r.raise_for_status()
        except httpx.HTTPError as exc:
            raise UpstreamError(f"PubMed request failed: {type(exc).__name__}: {exc}") from exc

        articles = parse_articles(r.text)
        order = {pmid: i for i, pmid in enumerate(ids)}
        articles.sort(key=lambda a: order.get(a["pmid"], len(order)))
        citations = [
            Citation(
                title=a["title"] or f"PubMed {a['pmid']}",
                url=f"https://pubmed.ncbi.nlm.nih.gov/{a['pmid']}/",
                source_type="pubmed",
                identifier=f"PMID:{a['pmid']}",
            )
            for a in articles
        ]
        return ToolResult(content={"query": args.query, "results": articles}, citations=citations)
