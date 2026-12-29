# Sage: layers and shared terms

Read this before describing, changing or reviewing Sage. It exists so that every person and
every AI assistant working in this repo (Claude Code, Gemini, Codex or anything else) uses
the same words for the same things. If a word here is wrong or missing, fix it here first.

## The one-line version

**Sage's brain is ours. Gemini is the language layer.**

## The metaphor

Think of Sage as a person.

- **The brain** is everything The Wellmate builds and owns: what Sage knows (our knowledge
  library), what it remembers about each person, its values and safety rules, its personality,
  the tools it can use, and the judgment about what to look at and what to do on each turn.
  All of it is our own code and data, in this repo and our databases. We can read it, test it
  and change it.
- **The language layer** is the part that reads and speaks. Like the language centre of a
  brain, it understands what someone wrote and turns what the brain hands it into a fluent,
  warm reply. It doesn't hold Sage's knowledge, memories or rules. It works only with what the
  brain gives it on each turn, and it can only *ask* to use a tool; the brain checks every
  request before anything runs.

The language layer is **Gemini on Vertex AI**, inside our Google Cloud account and under the
same Google Business Associate Agreement as the rest of the platform (decision D22). It's
rented and swappable: changing it changes how Sage sounds, not who Sage is.

One honest nuance: within a single turn the language layer also does some reasoning, such as
deciding which tool to ask for and how to word an answer. But it reasons only over what the
brain hands it, and it keeps nothing between turns. Everything Sage carries forward is stored
and controlled by the brain.

### Words to use, words to avoid

| Say | Not | Why |
|---|---|---|
| "the brain" for the Wellmate-built layers | "the brain" for Gemini | This mix-up has already caused confusion |
| "the language layer" or "Gemini" | "the AI", "the agent", "the model" on its own | Too vague; people hear different things |
| "load into the knowledge library" | "train Sage", "train the model" | We never train a language model; we add vetted, credited knowledge |
| "Sage" | "the bot", "Claude", "Gemini" when you mean Sage | Sage is the whole system, not the rented part |
| "The Wellmate" | "Wellmate" alone | House style |

## The layers

A request travels down this list and the reply travels back up. Each layer names the folder
where it lives.

| # | Layer | What it does | Where |
|---|---|---|---|
| 1 | **Input** | Receives a message from the app (with the person's sign-in token and context like their time zone) or a scheduled job from Cloud Scheduler. Checks who is asking. | `engine/api.py`, `engine/auth.py`, `engine/job_auth.py` |
| 2 | **Safety gate** | Screens every message for crisis language *before anything else sees it*. A crisis gets a fixed, human-written reply with local help lines; the language layer is never asked. | `safety/` |
| 3 | **The brain** | Everything below in 3a to 3f. Ours. | see rows |
| 3a | Knowledge | The knowledge library (about 20,000 credited passages, searched by meaning) and PubMed for current research. Every health claim traces to a citable source. | `data/`, `tools/knowledge.py`, `tools/literature.py`, table `sage_knowledge_chunks` |
| 3b | Memory | Per-person profile facts (remembered or forgotten on request), summaries of past conversations, and the current conversation. | `memory/`, `engine/conversations.py`, `engine/jobs.py` |
| 3c | Persona and rules | Sage's character and voice (warm, avuncular, curious, a little quirky), how it shows care, its humor and the joke drawer, and the content rules (educational not medical advice, no weight targets, sensitive topics only when raised). | `persona/sage.md`, `persona/jokes.txt`, `engine/humor.py`, `safety/`, the rules in `CLAUDE.md` |
| 3d | Context assembly | Decides what the language layer sees on this turn: persona, profile, recent summaries, Age Well snapshot, history. | `engine/context.py` |
| 3e | Orchestration (the turn loop) | Runs the turn: calls the language layer, validates any tool request, runs the tool for this person only, repeats up to a limit, saves everything. | `engine/agent.py` |
| 3f | Tools | What Sage can do: search the library, search PubMed, remember and forget, find a practitioner. Planned: web search, goals, Age Well. | `tools/` |
| 4 | **Language layer** | Gemini on Vertex AI. Reads the context, may ask for tools, writes the reply. A second, lighter Gemini model handles background work: the crisis model check, conversation summaries, the eval judge. | `engine/model_adapter.py`, settings `CHAT_*` and `BACKGROUND_*` |
| 5 | **Output** | Streams the reply to the app as it's written, with citations, safety notices and a request ID on every response and error. | `engine/api.py`, `docs/endpoint-contract.md` |
| 6 | **Data stores** | Supabase holds the engine's data (`sage_` tables). Firestore holds the app's profile and diary. The Age Well engine and Provider Finder are separate services Sage calls. | `supabase/`, `engine/db.py` |
| 7 | **Runtime and quality** | Cloud Run runs the engine; Cloud Scheduler runs background jobs; Secret Manager holds keys. Every turn is logged with cost, timing, tools and safety level (never message text). Evals grade Sage before changes ship. | `deploy/`, `engine/turn_log.py`, `evals/` |

## How this compares to typical "agent stack" diagrams

Popular diagrams of agent systems show many of the same layers filled with off-the-shelf
frameworks (LangChain, LangGraph, CrewAI, Pinecone, Guardrails AI and so on). We deliberately
build these layers ourselves (decision D2), so every behavior is in code we can read, test and
take to a security review. The rough equivalents:

| Typical layer | Usual off-the-shelf choice | Ours |
|---|---|---|
| Foundation model | GPT, Claude, Gemini | Gemini on Vertex AI (the language layer) |
| Planning and reasoning | LangGraph, CrewAI, AutoGen | The turn loop (`engine/agent.py`) plus the persona |
| Memory | Pinecone, LangChain Memory | Supabase with pgvector (`memory/`, `sage_` tables) |
| Tool use | LangChain tools, function calling | Our tool registry with validated inputs (`tools/`) |
| Orchestration | n8n, Make, LangGraph | Cloud Run plus Cloud Scheduler jobs |
| Safety guardrails | Guardrails AI, NeMo Guardrails | Our crisis screen and hard rails (`safety/`) |
| Monitoring and feedback | PromptLayer, LLMonitor | Turn logs and our eval runner (`evals/`) |

## Glossary

- **Sage**: the whole conversational guide, brain and language layer together.
- **The brain**: every Wellmate-built layer of Sage (3a to 3f above).
- **Language layer**: Gemini on Vertex AI; reads and writes language; rented and swappable.
- **Chat model / background model**: the two Gemini models in the language layer. The chat
  model talks to people; the background model does summaries, the crisis model check and eval
  judging.
- **Engine**: the code in `sage-engine/`, deployed as the Cloud Run service `sage-engine`.
- **Turn**: one message from a person and Sage's complete reply, including any tool use.
- **Context**: everything the brain hands the language layer for one turn.
- **Knowledge library**: our vetted, credited reference passages in Supabase. Material goes in
  only with a named publisher (decisions D20, D21).
- **Passage**: one searchable piece of the library, about 1,800 characters.
- **Citation**: the source shown with a claim, always real and checkable.
- **Profile fact**: one thing Sage remembers about a person, which they can ask it to forget.
- **Session summary**: a short note written after a conversation ends, so Sage remembers it.
- **Persona**: Sage's voice and guidance, in `persona/sage.md`.
- **Crisis screen**: the check that runs on every message first (rules, then a model check).
- **Hard rails**: the three things never left to judgment: the crisis screen runs first,
  every tool request is validated, and Age Well scores come only from the Age Well engine.
- **Tool**: something Sage can ask the brain to do, such as search the library.
- **Evals**: test conversations with expected behaviors, graded automatically.
- **Turn log**: the per-turn record of cost, timing, tools and safety level; never message text.
- **Age Well engine**: the separate service that computes Age Well scores; Sage reads them.
- **Provider Finder**: the separate practitioner search service (`app/` in this repo).
- **The app**: The Wellmate web app people use; it talks to the engine over `/v1/chat`.
