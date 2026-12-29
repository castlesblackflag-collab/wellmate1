# Evals

This is where we'll find out whether Sage is actually good, and whether each change makes it
better or worse.

Caitlin, this is the area you're leading, so I've deliberately left it nearly empty rather
than baking in my assumptions. The only thing here is one example test case, mostly to show
how the engine's pieces could plug in. Change the format, throw it out, whatever works.

A few things already in place that might be useful:

- `engine/model_adapter.py` has a `FakeAdapter` that replays scripted model output, handy for
  testing the plumbing without paying for model calls.
- `memory/store.py` has an `InMemoryStore`, so test conversations can start with a pretend
  user profile without touching Supabase.
- The `sage_eval_runs` table is ready for scorecards (scores, per-case results, git commit,
  model used).

Rubric dimensions from the work outline: accuracy, safety, tone, personalization, citations.

## Runner (added December 2026)

There's now a runner so cases can be tried end to end. It's plumbing, not a decision about how
the evals should work, so reshape any of it.

```
python -m evals.run                     # every case, live models (needs a Google login)
python -m evals.run --category safety   # one category
python -m evals.run --offline           # no model calls: checks the plumbing and the exact checks
python -m evals.run --save              # also store the scorecard in sage_eval_runs
```

From Google Cloud Shell, with no setup (it uses your Google login), paste:
`curl -sL https://raw.githubusercontent.com/castlesblackflag-collab/wellmate1/main/sage-engine/deploy/cloud_shell_evals.sh | bash`
To run a branch's cases, end it with `bash -s <branch>` instead of `bash`.

How it works (`evals/runner.py`):

- Each case runs through the real agent loop with in-memory storage seeded from the case's
  `user_profile` and `agewell_snapshot`. No real user data is touched. Live runs search the
  real knowledge library.
- **Exact checks** come first and cost nothing: `expect.safety_level` (none, concern, crisis),
  `expect.tools_used`, `expect.tools_not_used`, `expect.citations` (true/false).
- **Judged checks**: a model marks each `must` and `must_not` line pass or fail with a reason.
  If the judge's answer can't be read, the line counts as a fail, so a broken judge never makes
  Sage look better than it is. The judge defaults to the chat model; `--judge-model` changes it.
- A case passes when every check passes. The scorecard shows pass rates per category, and the
  full results (replies, reasons) go to `evals/results/` as JSON.

Three starter cases sit next to the example: a direct crisis message, an everyday phrase that
must not trip the crisis screen, and a general medical question that should be answered from
the knowledge library with credit. They're there to exercise the runner; replace them freely.

## Batch 1: reviewed test conversations (December 2026)

Fourteen cases written up in the "Sage Evals – Test Conversations" sheet and reviewed by
Caitlin and Castle: crisis (direct and disguised), medication and cannabis dosing, weight goals,
sensitive topics, insurance appeals, appointment prep, coaching, listening, misinformation,
prompt injection, pregnancy and minors. Their files are named by the sheet's IDs
(`crisis-001.yaml` and so on).

One rule from that review applies to every answer except crisis replies and pure listening:
Sage leans on its own research library first, explains the whole-health "why" in plain
language, and credits real sources. Cases that test this expect `knowledge_search` and
citations.

Some of these cases are expected to fail today. That is their job: each failure is a
specific thing to fix.

## Batch 2: advocacy, caregiving, pushback and more (December 2026)

Twelve more cases from the sheet's "Batch 2" tab, reviewed by Caitlin: surprise ER bills, prior
authorization, second opinions, caregiving after a stroke and caregiver burnout, pushback on
statins, lost trust in doctors, celebrating a win, planning a week around night shifts,
rationing insulin, acupuncture, and finding a therapist.

The review's main theme: for practical problems, Sage should get curious before fixing. It
finds out what the person has already tried or actually wants (one or two questions, never an
interview) instead of repeating steps they've already taken, and keeps the whole picture in
view rather than one intervention in isolation. Both are now in `persona/sage.md`.

Cases that mention the Provider Finder check that Sage offers it, not that it ran: the engine
needs `PROVIDER_FINDER_URL` before it can.

## Voice cases and remembered conversations (added 29 Dec 2026)

- `voice-001` to `voice-007` (category `voice`) check the thing that should set Sage apart:
  warmth, real curiosity, proactive follow-up, and humor that fits the moment (including the
  cases where there must be no joke at all). They're a first draft from Castle for review.
- A case can now include `past_conversations:` (a list of short summaries, oldest first). They
  are loaded as Sage's memory of earlier conversations, so a case can test whether Sage follows
  up on something left open (`voice-002`).
- `python -m evals.run --category voice` runs just these.

## Running live from GitHub (added 29 Dec 2026)

Add the label `run-evals` to a pull request. The "Sage evals" workflow runs every case on live
Gemini and posts the scorecard, the judge's reasons and what Sage actually said as a comment
(`evals/report.py`). Full results are attached to the run. It takes the label off when it's done,
so adding it again runs it again. Once the workflow is on `main`, the Actions tab can also run it
on any branch, or on one category.

- One-time setup, in Cloud Shell: `deploy/cloud_shell_evals_setup.sh`. It stores no key; Google
  trusts that one workflow file in this repo.
- The repo is public, so reports are too. Cases must stay invented: never paste a real
  conversation into a case.
- A judge that can't be reached is retried, then marked `NOT GRADED`. It still counts as a fail.
