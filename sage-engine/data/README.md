# Data: Sage's knowledge library

Sage answers from three places: what the model already knows, research it looks up on PubMed
(`literature_search`), and this library (`knowledge_search`). The library is the vetted,
fast, cheap layer: plain-language health information Sage can quote and credit.

## What's in it (December 2026)

About **20,000 passages**, every one credited to the organization that wrote it:

| Publisher | Passages |
|---|---|
| Genetic and Rare Diseases Information Center (NIH) | ~7,000 |
| MedlinePlus Genetics (formerly Genetics Home Reference) | ~6,100 |
| National Cancer Institute | ~1,900 |
| National Institute of Diabetes and Digestive and Kidney Diseases | ~1,700 |
| National Heart, Lung, and Blood Institute | ~1,200 |
| NIHSeniorHealth (now National Institute on Aging) | ~1,100 |
| National Institute of Neurological Disorders and Stroke | ~1,100 |
| MedlinePlus (National Library of Medicine) | ~1,000 |
| The Wellmate: Foundations of Whole Health | 461 |
| Centers for Disease Control and Prevention | ~380 |

The NIH material is the MedQuAD collection (Ben Abacha and Demner-Fushman, BMC
Bioinformatics, 2019; CC BY 4.0), gathered from NIH websites in 2017. Each passage carries that
year, and Sage is told to confirm anything time-sensitive with current research.

Cleaning removed about 1,100 answers that were only lists of links, a handful that were just
the question repeated, and exact duplicates. Long answers are split into passages of up to
about 1,800 characters, each starting with its question.

## What's not in it, and why

Every excluded file is listed in `data/library.py` with its reason. In short:

- **QA 40K / Medical_Intelligence_DatasetQA:** the same NIH questions again, plus ~24,000
  anonymous forum-style doctor replies and generated symptom-to-diagnosis answers, some of
  them medically wrong. Nothing to credit.
- **NHSQA_500 / healthcare assist AI QA training** (identical): AI-generated answers written
  in the NHS's name, with figures and references that would each need checking.
- **mental health QA:** mixed, unknown origins. Can come in if we confirm the source.
- **disease_dataset / Diseases_Symptoms:** symptom-to-disease tables of unknown origin, and
  mapping symptoms to a disease is a diagnosis.
- **food-allergy-analysis (Zenodo):** patient-level research data. Useful for statistics,
  not for quoting.

## Building and loading

Raw files go in `data/raw/` and outputs in `data/working/`; both stay out of git.

```
data/raw/medquad/    the nine NIH topic CSVs + medical_QA_AI_train.csv (for question types)
data/raw/wellmate/   Full_Foundations_of_Whole_Health_Q_A.xlsx
```

From `sage-engine/` (or ask Claude Code):

1. `python -m data.library build` writes `data/working/library.jsonl` and a report.
2. `python -m data.load_library --dry-run` shows counts and cost (about $0.53 for the full set).
3. `python -m data.load_library` embeds and loads it into Supabase. Safe to stop and re-run;
   passages already loaded are skipped before anything is paid for.
4. `python -m scripts.live_check` then shows the knowledge search function answering.

**Already built:** the finished library is also available as `sage_knowledge_library.jsonl.gz`
(shared outside git). Put it in `data/working/` and run
`python -m data.load_library --file data/working/sage_knowledge_library.jsonl.gz`; no raw files
needed.

## Adding new material

1. Put the files in `data/raw/<folder>/`.
2. Add a `Source` in `data/library.py`: who published it (that's who Sage credits), a URL, and
   a loader. Q&A tables and plain-text/Markdown documents work today; PDFs, web pages and
   structured data each get a loader when we have real examples.
3. Build, check the report, load. Only new passages are embedded.

Rule of thumb: if we can't say who wrote it, Sage shouldn't quote it.


## Loading in production (December 2026)

Loading from Cloud Shell was too slow for a browser session (about 25 passages every couple of
minutes, cause not yet diagnosed). So the deployed service loads the library itself:

- `deploy/cloud_shell_deploy.sh <passphrase>` bakes the encrypted library file into the image.
- Cloud Scheduler job `sage-load-library` calls `POST /internal/jobs/load-library` every
  10 minutes. Each call works for up to 8 minutes (`LIBRARY_JOB_SECONDS`), skips passages
  already loaded, and returns `in_progress` with `avg_batch_seconds`, or `complete`.
- `/ready` shows `knowledge_passages`, so progress is visible without opening Supabase.
- Cloud Run logs for `sage-engine` show each slice ("load_library_slice finished") and any
  hiccups, which is where to look if it stays slow.

Once it reports `complete`, the scheduler job can be deleted or left; it costs one count query.
