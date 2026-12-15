# Setup notes

A starting point for getting the engine running in Google Cloud and on our own machines.
Caitlin, setup is your area in the work outline, so treat what's here as a rough first pass and reshape it however makes sense once you've been through it for real. I've
written the console steps the way I understand them, but they haven't all been clicked
through yet, so anywhere the screens look different, your version wins.

The checklist of accounts and keys is in `config/secrets-inventory.md`.

## 1. Google Cloud (project `wellmate-i`)

**Turn on the APIs.** APIs & Services > Library, then enable:
Vertex AI API, Cloud Run Admin API, Cloud Build API, Secret Manager API.

**Model access.** The language layer is Gemini (decision D22). Vertex AI > Model Garden >
search "Gemini" > open the chat and background models chosen for the bake-off > Enable. Note the exact model IDs shown (they include a version suffix) and the
regions offered; those go into `CHAT_MODEL`, `BACKGROUND_MODEL` and `MODEL_REGION`. Check
Gemini Flash shows as available too, for the bake-off.

**A service account for the engine.** IAM & Admin > Service Accounts > Create:
- Name: `sage-engine`
- Roles: Vertex AI User, Secret Manager Secret Accessor

**Secrets.** Security > Secret Manager > Create secret, one per key in the inventory. Use the
exact names from the inventory so they match the code.

## 2. Supabase (project `sagev2`, organization `wellmate`)

sagev2 is linked to this repo through Supabase's GitHub integration, so database changes
deploy themselves: every merge to `main` applies any new files in `supabase/migrations/`.
For that to work, two settings in sagev2 need to point at the right place
(Project Settings > Integrations > GitHub):

- **Working directory:** `sage-engine` (the folder that holds `supabase/`)
- **Production branch:** `main`

Then:

1. After the next merge to `main`, check the deployment under the integration's deployment
   history. Table Editor should show seven `sage_` tables, and `sage_conversations` has a
   `summarized_at` column.
2. If the integration isn't set up or a deploy fails, the manual route still works:
   SQL Editor > New query > paste each migration file, oldest first > Run. Each file is safe
   to run again.
3. Project Settings > API: the Project URL goes in `SUPABASE_URL`, the `service_role` key
   goes into Secret Manager as `SUPABASE_SERVICE_KEY`.

Free Supabase projects pause after about a week without activity. Fine while we build; worth
upgrading before real users rely on Sage.

## 3. Deploying to Cloud Run

**The quick way.** Open Cloud Shell (shell.cloud.google.com, signed in to the account that owns
`wellmate-i`) and paste:

```
curl -sL https://raw.githubusercontent.com/castlesblackflag-collab/wellmate1/main/sage-engine/deploy/cloud_shell_deploy.sh | bash
```

`deploy/cloud_shell_deploy.sh` turns on the needed APIs, deploys `main` from source, sets the
production variables and the Supabase secret, creates the `sage-scheduler` account and the
15-minute job (section 4), and prints `/health` and `/ready`. It's safe to re-run, and each
re-run deploys the latest `main`. Chat stays off. `/ready` also shows `knowledge_passages`, the
number of library passages loaded.

**The console way**, if you'd rather click through it or need to change something:

Cloud Run > Deploy container > Service > "Continuously deploy from a repository":
- Repository: `castlesblackflag-collab/wellmate1`, and the branch we deploy from
- Build context directory: `sage-engine` (the engine lives in this folder of the repo)
- Build type: Python via Google Cloud's buildpacks (it picks up the Procfile, no Dockerfile)
- Service name `sage-engine`, region `us-central1`
- Authentication: allow unauthenticated invocations (the engine checks Firebase sign-in itself)
- Security tab: service account `sage-engine`
- Variables & Secrets: plain variables `ENVIRONMENT=production`, `SUPABASE_URL`, model names;
  each secret added with "Reference a secret" using the same name as the variable

Once it's up, opening `<service URL>/health` should show `"status": "ok"`, and `/ready` shows
what's still missing.

## 4. Background job (Cloud Scheduler)

1. IAM & Admin > Service Accounts > Create `sage-scheduler` (no roles needed on the project).
2. Cloud Run > `sage-engine` > Permissions > grant `sage-scheduler` the **Cloud Run Invoker** role.
3. Cloud Scheduler > Create job:
   - Frequency `*/15 * * * *`, any time zone
   - Target: HTTP, POST, URL `<service URL>/internal/jobs/close-idle`
   - Auth header: **Add OIDC token**, service account `sage-scheduler`, audience = the service URL
4. On the Cloud Run service, set `JOB_AUDIENCE` to the service URL and `JOB_INVOKER_EMAIL` to
   the `sage-scheduler` account's email.
5. "Force run" the job once; its log should show `close_idle_conversations finished`.

## 5. Model prices

Fill `MODEL_PRICES` on the Cloud Run service with per-million-token prices from the Vertex AI
pricing page, for example
`{"<gemini model id>": {"input": 0, "output": 0, "cache_read": 0}}` with the real numbers.
Use the exact model IDs set in `CHAT_MODEL` and `BACKGROUND_MODEL`.

## 6. Live check

Once keys are in place, `python -m scripts.live_check` (from `sage-engine/`, or ask Claude
Code to run it) checks each setting, every Supabase table, the knowledge search function, a
one-word call to each model, and embeddings. It prints PASS, FAIL or SKIP for each with a
plain explanation, never shows secret values, and costs a fraction of a cent.
`--no-models` skips the model calls.

Running it on your own machine needs `gcloud auth application-default login` once for the
model calls, plus `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` in `.env`.

## 7. Running on your own machine

The easiest route is to ask Claude Code: "set up the sage-engine folder locally and run the
tests". Behind the scenes that's:

1. Install Python 3.13.
2. `pip install -r requirements-dev.txt`
3. Copy `.env.example` to `.env`, fill in what you have, and set `AUTH_DISABLED=true`.
4. `pytest` to run the tests, `uvicorn main:app --reload --port 8080` to run the server.
5. For model calls later: `gcloud auth application-default login` once, so your machine can
   reach Vertex AI with your own Google account.

## 8. GitHub

- Branch protection on the default branch: require a pull request and the "Sage engine CI" check to pass.
- Labels `WS1` to `WS9`, plus `bug` and `blocked`.
- A Project board with To do, In progress, Review, Done.
