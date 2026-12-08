"""Builds Sage's knowledge library from source files.

    python -m data.library build     # raw files in data/raw/ -> data/working/library.jsonl + report

Each source below says where its files live, who published the content (that's who Sage
credits), and whether it's included. Anything Sage might quote has to be traceable to a
real publisher, so sources whose origin we can't vouch for are listed with the reason they
are left out. Moving a source into the library is a deliberate change to this file.

To add new material: put the files in data/raw/<folder>/, add a Source entry, run build.
Q&A tables and plain text/Markdown documents work today; other kinds (PDFs, web pages,
structured data) get their own loader when we have them.
"""

import json
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from engine.knowledge import Chunk, content_hash

DATA_DIR = Path(__file__).resolve().parent
RAW = DATA_DIR / "raw"
WORKING = DATA_DIR / "working"

MAX_CHARS = 1800  # per chunk, question included (a folded-in last sentence can take it ~20% over);
# either way far under the embedding model's 2,048-token input limit
EMBED_PRICE_PER_1K_CHARS = 0.000025  # Vertex AI text embeddings, online, Dec 2026


# --- Cleaning and chunking -------------------------------------------------------------------


def clean(text) -> str:
    if text is None or (isinstance(text, float) and text != text):  # NaN from pandas
        return ""
    text = str(text).replace(" ", " ").replace("Â£", "£").replace("Ã©", "é")
    return re.sub(r"\s+", " ", text).strip()


def clean_question(q: str) -> str:
    q = clean(q)
    q = re.sub(r"\bWhat (is|are) \((?:are|is)\)", r"What \1", q)
    q = re.sub(r"\s+\?", "?", q).rstrip("|").strip()
    q = re.sub(r"\?{2,}", "?", q)
    if q and not q.endswith(("?", ".")):
        q += "?"
    return q[:1].upper() + q[1:]


def split_text(text: str, limit: int) -> list[str]:
    """Splits at sentence boundaries into pieces no longer than `limit` characters."""
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(-])", text)
    pieces, current = [], ""
    for s in sentences:
        while len(s) > limit:  # a single very long "sentence" (e.g. a list) is cut hard
            if current:
                pieces.append(current)
                current = ""
            pieces.append(s[:limit])
            s = s[limit:]
        if current and len(current) + 1 + len(s) > limit:
            pieces.append(current)
            current = s
        else:
            current = f"{current} {s}".strip()
    if current:
        pieces.append(current)
    # A short leftover sentence on its own reads as a fragment; fold it into the piece before.
    if len(pieces) > 1 and len(pieces[-1]) < 300 and len(pieces[-2]) + len(pieces[-1]) + 1 <= limit * 1.2:
        last = pieces.pop()
        pieces[-1] = f"{pieces[-1]} {last}"
    return pieces


# Answers that carry no information of their own: lists of links and stub page intros.
LOW_VALUE = re.compile(r"^(?:These resources (?:address|from)|On this page you'?ll find)", re.IGNORECASE)


def is_low_value(answer: str) -> bool:
    # Link lists, stub intros, and "answers" that are only a question (e.g. "Is X inherited?").
    return bool(LOW_VALUE.match(answer)) or (len(answer) < 150 and answer.rstrip().endswith("?"))


def qa_chunks(question: str, answer: str, *, source_id: str, base: dict, max_chars: int = MAX_CHARS) -> list[Chunk]:
    q, a = clean_question(question), clean(answer)
    if not q or len(a) < 20 or is_low_value(a):
        return []
    parts = split_text(a, max_chars - len(q) - 2)
    chunks = []
    for i, part in enumerate(parts, 1):
        meta = {**base["metadata"]}
        if len(parts) > 1:
            meta["part"] = f"{i}/{len(parts)}"
        chunks.append(
            Chunk(
                source_type=base["source_type"],
                title=q,
                content=f"{q}\n\n{part}",
                url=base.get("url"),
                source_id=source_id if len(parts) == 1 else f"{source_id}#{i}",
                metadata=meta,
            )
        )
    return chunks


def document_chunks(title: str, text: str, *, source_id: str, base: dict, max_chars: int = MAX_CHARS) -> list[Chunk]:
    """Plain text or Markdown: split on headings and blank lines first, then by sentence."""
    blocks = [clean(b) for b in re.split(r"\n\s*\n|\n(?=#)", text or "") if clean(b)]
    pieces, current = [], ""
    for block in blocks:
        for part in split_text(block, max_chars - len(title) - 2):
            if current and len(current) + 2 + len(part) > max_chars - len(title) - 2:
                pieces.append(current)
                current = part
            else:
                current = f"{current}\n\n{part}".strip()
    if current:
        pieces.append(current)
    return [
        Chunk(
            source_type=base["source_type"],
            title=title,
            content=f"{title}\n\n{p}",
            url=base.get("url"),
            source_id=f"{source_id}#{i}",
            metadata={**base["metadata"], "part": f"{i}/{len(pieces)}"},
        )
        for i, p in enumerate(pieces, 1)
    ]


# --- Sources ---------------------------------------------------------------------------------


@dataclass
class Source:
    key: str
    folder: str  # under data/raw/
    description: str
    include: bool
    reason: str  # why it's in or out
    publisher: str | None = None
    publisher_url: str | None = None
    source_type: str = "corpus"
    loader: Callable[["Source", Path], Iterator[Chunk]] | None = None
    files: tuple[str, ...] = ()  # file names expected in the folder (informational / validation)
    extra: dict = field(default_factory=dict)

    def base(self, **meta) -> dict:
        return {
            "source_type": self.source_type,
            "url": self.publisher_url,
            "metadata": {
                "publisher": self.publisher,
                "publisher_url": self.publisher_url,
                "source": self.key,
                **self.extra,
                **meta,
            },
        }


def _read_table(path: Path):
    import pandas as pd

    if path.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(path)
    return pd.read_csv(path, low_memory=False)


# MedQuAD (NIH question-answer collection, Ben Abacha & Demner-Fushman, BMC Bioinformatics 2019,
# CC BY 4.0). Each file came from one NIH website; the file decides who Sage credits.
MEDQUAD_PUBLISHERS = {
    "CancerQA.csv": ("National Cancer Institute", "https://www.cancer.gov"),
    "Genetic_and_Rare_DiseasesQA.csv": (
        "Genetic and Rare Diseases Information Center (NIH)",
        "https://rarediseases.info.nih.gov",
    ),
    # Labelled "growth_hormone_receptor" in the file, but the content is Genetics Home Reference,
    # which has since moved to MedlinePlus Genetics.
    "growth_hormone_receptorQA.csv": (
        "MedlinePlus Genetics (formerly Genetics Home Reference)",
        "https://medlineplus.gov/genetics/",
    ),
    "Diabetes_and_Digestive_and_Kidney_DiseasesQA.csv": (
        "National Institute of Diabetes and Digestive and Kidney Diseases",
        "https://www.niddk.nih.gov",
    ),
    "Neurological_Disorders_and_StrokeQA.csv": (
        "National Institute of Neurological Disorders and Stroke",
        "https://www.ninds.nih.gov",
    ),
    "Heart_Lung_and_BloodQA.csv": ("National Heart, Lung, and Blood Institute", "https://www.nhlbi.nih.gov"),
    "Disease_Control_and_PreventionQA.csv": ("Centers for Disease Control and Prevention", "https://www.cdc.gov"),
    "SeniorHealthQA.csv": ("NIHSeniorHealth (now National Institute on Aging)", "https://www.nia.nih.gov"),
    "OtherQA.csv": ("MedlinePlus (National Library of Medicine)", "https://medlineplus.gov"),
}


def _qtype_index(folder: Path) -> dict:
    """Question types (symptoms, treatment, ...) come from the combined MedQuAD file, if present."""
    path = folder / "medical_QA_AI_train.csv"
    if not path.exists():
        return {}
    df = _read_table(path)
    return {
        (clean(q).lower(), clean(a)[:200].lower()): t for q, a, t in zip(df.Question, df.Answer, df.qtype, strict=True)
    }


def load_medquad(source: Source, folder: Path) -> Iterator[Chunk]:
    qtypes = _qtype_index(folder)
    for name, (publisher, url) in MEDQUAD_PUBLISHERS.items():
        path = folder / name
        if not path.exists():
            continue
        df = _read_table(path)
        sub = Source(**{**source.__dict__, "publisher": publisher, "publisher_url": url})
        for i, row in enumerate(df.itertuples(index=False)):
            qtype = qtypes.get((clean(row.Question).lower(), clean(row.Answer)[:200].lower()))
            meta = {"dataset": "MedQuAD", "collected": "2017", "license": "CC BY 4.0"}
            if qtype:
                meta["question_type"] = qtype
            yield from qa_chunks(
                row.Question,
                row.Answer,
                source_id=f"medquad/{path.stem}/{i}",
                base=sub.base(**meta),
            )


def load_simple_qa(question_col: str, answer_col: str) -> Callable:
    def loader(source: Source, folder: Path) -> Iterator[Chunk]:
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() not in (".csv", ".xlsx", ".xls"):
                continue
            df = _read_table(path)
            for i, (q, a) in enumerate(zip(df[question_col], df[answer_col], strict=True)):
                yield from qa_chunks(q, a, source_id=f"{source.key}/{i}", base=source.base())

    return loader


def load_documents(source: Source, folder: Path) -> Iterator[Chunk]:
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() in (".txt", ".md"):
            title = path.stem.replace("_", " ").replace("-", " ").strip().capitalize()
            yield from document_chunks(
                title,
                path.read_text(encoding="utf-8", errors="replace"),
                source_id=f"{source.key}/{path.relative_to(folder)}",
                base=source.base(file=path.name),
            )


SOURCES: list[Source] = [
    Source(
        key="medquad",
        folder="medquad",
        description="NIH consumer health Q&A (MedQuAD): about 16,400 answers from 9 NIH websites",
        include=True,
        reason="Written by NIH institutes; each answer is credited to the institute that wrote it. Collected "
        "in 2017, so Sage should check current research for treatment specifics.",
        loader=load_medquad,
        files=(*MEDQUAD_PUBLISHERS, "medical_QA_AI_train.csv"),
    ),
    Source(
        key="wellmate-foundations",
        folder="wellmate",
        description="Foundations of Whole Health Q&A (461 pairs)",
        include=True,
        reason="The Wellmate's own whole-health content; credited to The Wellmate.",
        publisher="The Wellmate: Foundations of Whole Health",
        source_type="curated",
        loader=load_simple_qa("Question", "Answer"),
        files=("Full_Foundations_of_Whole_Health_Q_A.xlsx",),
    ),
    Source(
        key="documents",
        folder="documents",
        description="Any plain-text or Markdown documents dropped into data/raw/documents/",
        include=False,
        reason="Template for future material: give it a real publisher and URL, then switch include on.",
        loader=load_documents,
    ),
    # --- Not in the library, and why ---------------------------------------------------------
    Source(
        key="qa-40k",
        folder="excluded",
        description="QA 40K / Medical_Intelligence_DatasetQA (~40,400 rows)",
        include=False,
        reason="The MedQuAD questions again, plus about 24,000 anonymous forum-style doctor replies and "
        "generated symptom-to-diagnosis answers. Some are medically wrong; none can be credited.",
    ),
    Source(
        key="nhs-qa-500",
        folder="excluded",
        description="NHSQA_500 / healthcare assist AI QA training (500 rows, the same content twice)",
        include=False,
        reason="AI-generated answers written in the NHS's name, with specific figures and citations that "
        "would each need checking. Not published by the NHS.",
    ),
    Source(
        key="mental-health-qa",
        folder="excluded",
        description="mental health QA (172 rows)",
        include=False,
        reason="Mixed and unknown origins. Some answers read like NIMH material; if we can confirm the "
        "source, they can come in credited to it.",
    ),
    Source(
        key="disease-symptom-tables",
        folder="excluded",
        description="disease_dataset.xlsx (86 rows) and Diseases_Symptoms.csv (400 rows)",
        include=False,
        reason="Symptom-to-disease lookup tables of unknown origin. Mapping symptoms to a disease is a "
        "diagnosis, which Sage doesn't do.",
    ),
    Source(
        key="food-allergy-cohort",
        folder="excluded",
        description="food-allergy-analysis-Zenodo.csv (patient-level cohort records)",
        include=False,
        reason="Research data, not text to quote. Useful for statistics or Age Well research, not for the library.",
    ),
]


# --- Build -----------------------------------------------------------------------------------


def build(raw: Path = RAW, out: Path = WORKING / "library.jsonl") -> dict:
    out.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    report = {"sources": [], "excluded": [], "chunks": 0, "duplicates_skipped": 0, "characters": 0}
    with out.open("w", encoding="utf-8") as f:
        for source in SOURCES:
            if not source.include or source.loader is None:
                report["excluded"].append({"source": source.key, "what": source.description, "why": source.reason})
                continue
            folder = raw / source.folder
            if not folder.exists():
                report["sources"].append({"source": source.key, "chunks": 0, "note": f"no folder at {folder}"})
                continue
            count = 0
            for chunk in source.loader(source, folder):
                h = content_hash(chunk.content)
                if h in seen:
                    report["duplicates_skipped"] += 1
                    continue
                seen.add(h)
                f.write(chunk.model_dump_json() + "\n")
                count += 1
                report["characters"] += len(chunk.content)
            report["sources"].append({"source": source.key, "chunks": count})
            report["chunks"] += count
    report["estimated_embedding_cost_usd"] = round(report["characters"] / 1000 * EMBED_PRICE_PER_1K_CHARS, 2)
    report["output"] = str(out)
    return report


def read_library(path: Path) -> Iterator[Chunk]:
    import gzip

    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield Chunk.model_validate_json(line)


def main(argv: list[str]) -> int:
    if argv[:1] != ["build"]:
        print(__doc__)
        return 2
    report = build()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
