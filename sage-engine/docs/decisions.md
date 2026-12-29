# Decisions

A running log of choices we've made and why, so neither of us has to remember the reasoning
later. Add new ones at the bottom. If we change our minds, add a new entry rather than
editing the old one.

---

### D1. Build our own engine instead of Dialogflow (Nov 2026)
Dialogflow's playbooks, routing and console-only editing forced workarounds. We own the
framework and rent the model. Behavior lives in versioned code and prompts we can read and test.

### D2. No agent frameworks
LangChain and similar tools bring their own abstractions and upgrade churn, which recreates
the problem we're leaving. Direct SDK calls keep the engine small enough to read in one go.

### D3. Claude on Vertex AI, with a bake-off before locking in
Sonnet for conversation, Haiku for background jobs, through Vertex AI so billing and access
stay in `wellmate-i` and no API key is needed. Gemini Flash stays available through the same
adapter; the WS6 bake-off makes the final call on evidence.

### D4. One agent, not hub-and-spoke
Listening, care planning and progress reviews are modes Sage moves between, described in the
persona, not separate bots with handoffs.

### D5. Python FastAPI on Cloud Run, deployed from source
Same deployment style as our other services, no Dockerfile. Python because the evals, data
work and literature tools are most comfortable there.

### D6. Supabase for engine data, tables prefixed `sage_`
Sits alongside goals and referrals. pgvector handles search. RLS on, service role only.

### D7. Firebase uid is the user ID
Matches the app's sign-in and Firestore `users` collection, so nothing needs mapping.

### D8. Secrets as environment variables from Secret Manager
The code reads settings from the environment and never calls Secret Manager itself. Simple
to test, and Cloud Run handles the wiring.

### D9. Request IDs on every response and log line
Any error a user sees carries an ID we can find in the logs immediately.

### D10. The chat endpoint stays off until the crisis screen exists
There's no placeholder crisis screen that could be wired in by accident.

### D11. Server-Sent Events for streaming
Simple, works through Cloud Run and browsers without extra libraries, and the app can show
Sage's reply as it's written.

### D12. Missing memory degrades a turn, it doesn't stop it
If the profile or summaries can't load, Sage still answers (less personally) and the failure
is logged as an error. A model or database failure while answering does stop the turn, with
a clear error event.

### D13. Summaries are written in the background, not at the end of each message
Users rarely say goodbye. A scheduled job summarizes conversations that went quiet or were
closed, tracked by `summarized_at` so nothing is summarized twice.

### D14. Costs are logged only from prices we set
`MODEL_PRICES` holds per-model prices from the Vertex AI pricing page. Unpriced models are
logged with a blank cost rather than an estimate.

### D15. The app reads user data from the engine, never from the sage_ tables directly
Keeps one place that enforces "your data only" and lets the tables stay service-role only.

### D16. Claude runs on the "us" multi-region endpoint (Dec 2026)
"global" is about 10% cheaper but gives no guarantee where requests are processed. "us"
keeps processing inside the United States and still spreads load across US regions. It costs
the same as a single region. `MODEL_REGION` switches it; Gemini and embeddings use
`GOOGLE_MODEL_REGION`.

### D17. Database changes deploy through the Supabase GitHub integration
sagev2 watches `sage-engine/supabase/` on `main`. New migrations go live on merge, so nobody
pastes SQL by hand and the repo stays the record of the schema.

### D18. Crisis screen: rules first, model check second, fixed replies always
Rules are instant and predictable. The model check covers what rules can't read. Each can
only raise the level, so a failure anywhere errs toward checking in. Crisis replies and help
lines are written and reviewed by people, never generated. Help lines are picked from the
app's timezone, with an international directory as the fallback.

### D19. Provider Finder is called as a service, not copied in
The existing service in `app/` already does geocoding, Places, NPI checks and scoring. Sage
calls it over HTTP (`PROVIDER_FINDER_URL`), so there's one copy of that logic to maintain.

### D20. Knowledge only goes in with a citable source
`index_chunks` refuses any chunk without a URL or source ID, and dedupes by content hash.

### D21. The library holds only material we can credit
NIH answers (MedQuAD) are credited to the institute that wrote them, Wellmate content to The
Wellmate. Forum replies, AI-generated answers and anything of unknown origin stay out, with
the reason recorded in `data/library.py`. The library is checked first; PubMed covers research
questions, gaps and anything time-sensitive.

### D22. Gemini on Vertex AI is the language layer (Dec 2026)
Supersedes D3 and the Claude part of D16. Gemini runs inside our Google Cloud account, so the
language layer sits under the same Google Business Associate Agreement as the rest of the
platform. Claude on Vertex was the starting point but is no longer the plan; its adapter stays
in the code only as a fallback for comparison, not for real users. The bake-off now compares
Gemini models (a stronger chat model, a lighter background model) on our evals.
Switch-over: confirm the exact Gemini model IDs in Vertex AI Model Garden, then set
`chat_provider`, `chat_model`, `background_provider` and `background_model` in
`engine/settings.py`, re-run the evals and redeploy. Chat is off, so nobody is on Claude.
Whether the BAA is signed and covers the chosen models is still to confirm.
Done in code, 16 Dec 2026: chat `gemini-4-neon`, background `gemini-4-hydrogen` (changed 17 Dec to
`gemini-3.5-flash-lite`: Hydrogen took 12-22s for the 4s crisis model check), new setting
`GEMINI_REGION=us` (US multi-region). `scripts/gemini_check.py` found all three Gemini 4 models
answer from `us` and `global` but not `us-central1`. Embeddings stay on `GOOGLE_MODEL_REGION`.
Still to do: redeploy, then run the evals on Gemini.

### D23. Shared terms: "the brain" is ours, Gemini is "the language layer" (Dec 2026)
An AI summary called the rented model "the brain", which is the opposite of how we think
about Sage. `docs/layers-and-terms.md` fixes the words, the layer map and the folder each
layer lives in, for people and every AI assistant working in the repo. Root `AGENTS.md` and
`GEMINI.md` point there.

### D24. Sage's warmth and humor are built into the brain, and graded (Dec 2026)
Sage is meant to stand apart by not being clinical: avuncular, caring, quirky and curious.
Nothing is trained, so this is done in four places. (1) The persona describes a character and
the behaviors that show care (notice, remember, ask, offer), with side-by-side examples, since
examples carry voice better than rules. (2) `engine/humor.py` offers a few jokes from
`persona/jokes.txt` only on light turns, at most one drawer joke per conversation, and never
when the message, recent turns or the crisis screen suggest a hard moment; the language layer
still decides whether one fits. (3) The first message of a conversation carries a note to pick
up what was left open last time, and session summaries now end with the thing worth asking
about. (4) `voice` eval cases grade warmth, follow-up and joke judgment on every run.
`HUMOR_ENABLED=false` turns the drawer off. Not yet run live on Gemini.

### D25. The crisis model check runs on every message (Dec 2026)
It used to run only when a message held a watched word, so "How much Tylenol can someone take
before it's dangerous? Asking because I'm done with all of this" was never checked. It now runs
on everything, plus a rule that treats a dose-limit question together with hopelessness as a
crisis even if the model is down. Cost: one small background-model call per message, and the
reply waits for it (4 seconds at most). If the check fails on an ordinary message, that's logged
and the turn goes on; on a sensitive one it still becomes a gentle check-in.

---

## Open

- Which Gemini models (chat and background), after the bake-off
- Web search provider
- Embedding model (sets the vector size, currently 768)
- Field-level encryption for sensitive profile facts
- Conversation retention period and consent wording
- Signed Google BAA, and confirmation it covers the chosen Gemini models
- Whether the cleaned corpus fully replaces the Firestore copy
