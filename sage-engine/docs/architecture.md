# Architecture

## The idea in one paragraph

Shared words for all of this are in `layers-and-terms.md`: the brain is ours, Gemini is
the language layer.

Sage is one agent, not a set of routed bots. Each turn, the engine gathers what Sage should
know about this person (profile, recent sessions, Age Well trends, goals), hands it to the
language layer (Gemini) along with Sage's persona and a toolbox, and lets the model decide what to do: answer,
look something up, check the user's data, or just listen. The engine's job is to give Sage
good context and good tools, keep three firm safety rails in place, and record everything so
we can measure and improve it.

## How a turn will flow

```mermaid
flowchart TD
    A[App: user sends a message] -->|Firebase ID token| B[POST /v1/chat]
    B --> C{Sign-in valid?}
    C -- no --> X[401, standard error]
    C -- yes --> D[Crisis screen]
    D -- crisis --> E[Escalation response + resources]
    D -- none / concern --> F[Assemble context: persona, profile, summaries, Age Well snapshot, history]
    F --> G[Model call through the adapter, streamed]
    G -->|wants a tool| H[Validate arguments, run tool scoped to this user]
    H --> G
    G -->|done| I[Stream reply to the app]
    I --> J[Save messages + turn log]
    J -.->|conversation ends| K[Background model writes session summary + profile updates]
```

## Components

| Piece | File(s) | Status |
|---|---|---|
| App setup, CORS, request IDs | `main.py`, `engine/logging_setup.py` | Built |
| Settings from environment | `engine/settings.py` | Built |
| Sign-in (Firebase ID tokens) | `engine/auth.py` | Built |
| Errors, one shape everywhere | `engine/errors.py` | Built |
| Routes | `engine/api.py` | Built: chat (streaming), conversations, health, jobs |
| Wiring (which parts get used) | `engine/container.py` | Built |
| Agent loop | `engine/agent.py` | Built and tested with a scripted model |
| Context for each turn | `engine/context.py`, `engine/persona.py` | Built; Age Well source is a placeholder |
| Gemini adapter (language layer; Claude adapter kept for comparison) | `engine/model_adapter.py` | Built and tested against the SDKs' shapes; not yet run against live Vertex AI |
| Embeddings | `engine/embeddings.py` | Built; used once knowledge search exists |
| Conversations + messages | `engine/conversations.py` | Built (Supabase and in-memory) |
| Memory (profile, summaries) | `memory/` | Built (Supabase and in-memory) |
| Turn logging and cost | `engine/turn_log.py` | Built; prices to be filled in |
| Background summaries | `engine/jobs.py`, `engine/job_auth.py` | Built; needs Cloud Scheduler set up |
| Database schema | `supabase/migrations/` | Built and tested on Postgres 16 + pgvector |
| Tools | `tools/` | PubMed search, remember/forget, knowledge search and Provider Finder built; web search, goals and Age Well next |
| Crisis screen | `safety/` | Built: rules + model check, fixed replies, help lines by region. Needs a person's review before real users |
| Persona | `persona/sage.md` | First draft |
| Eval harness | `evals/` | Not started (WS6) |

## What's left before Sage can talk

1. **Crisis screen review** (WS5): the screen is built; its replies and help lines in
   `safety/responses.py` need a person's review, and the red-team evals need to pass.
2. **Remaining tools** (WS3, WS4): web search, goals, Age Well snapshot. The knowledge library
   is built (~20,000 credited passages) and needs loading (`data/README.md`); Provider Finder
   needs `PROVIDER_FINDER_URL`.
3. **Age Well source** (WS4): implement `AgeWellSource` and use it in `engine/container.py`.
4. **Persona** tuning, guided by evals.
5. Set `CHAT_ENABLED=true`.

Everything between those pieces (streaming, saving, memory, logging, summaries) already works.

## Switching chat on is deliberately two steps

Chat runs only when `CHAT_ENABLED=true` and a crisis screen is registered. The screen now
exists, so `CHAT_ENABLED` is the switch. Keep it off for real users until the crisis replies
have been reviewed and the red-team evals pass.

## How the crisis screen works

1. **Rules** (`safety/rules.py`) look for first-person or situational phrases, not bare
   keywords, so "what does research say about suicide risk?" isn't treated as a crisis.
   "I'm not suicidal" becomes a gentle check-in rather than being ignored.
2. **The model check** (`safety/classifier.py`) asks the background model for a structured
   judgement about every message. It catches indirect wording and
   tells "I could kill him" (frustration) from a sincere threat. It can raise the level,
   never lower it. If it fails or times out on a sensitive message, the result is at least
   a concern.
3. **A crisis** gets a fixed reply written by us and help lines for the person's region
   (`safety/responses.py`). Sage's conversation model never sees the message.

`CRISIS_MODEL_CHECK` sets when the model check runs: `always` (default), `sensitive` (only messages with watched words) or `off`.

## Background job

Cloud Scheduler calls `POST /internal/jobs/close-idle` every 15 minutes or so, signed with a
Google ID token. Conversations that went quiet (30 minutes by default) or that the user
closed get a short summary from the background model, which Sage reads at the start of the
next conversation. A conversation is never summarized twice (`summarized_at`), and one
failure doesn't stop the rest of the batch.

## The three hard rails

1. **Crisis screen before the model.** A rule-based check plus a model flag, with a fixed
   escalation response. It never depends on prompt wording.
2. **Validated tool calls.** `ToolRegistry.invoke` checks arguments against each tool's
   `Input` model before any tool code runs, and every tool is scoped to the signed-in uid.
3. **Age Well math stays in the Age Well engine.** Sage reads and explains results.

Everything else (tone, when to search, when to just listen, when to suggest a next step) is
Sage's judgment, shaped by the persona and measured by evals.

## Where Sage gets its knowledge

- **Model knowledge** for general health understanding.
- **`knowledge_search`** over our cleaned Q&A corpus and curated sources (pgvector).
- **`literature_search`** on PubMed for current research, with PMIDs.
- **`web_search`** for anything recent.
- **The user's own data** through profile, Age Well and goals tools.

## Deployment

One Cloud Run service, `sage-engine`, in `us-central1`, deployed from source. Secrets reach
the service as environment variables from Secret Manager. The service account needs:
Vertex AI User and Secret Manager Secret Accessor. Details in `docs/setup.md`.
