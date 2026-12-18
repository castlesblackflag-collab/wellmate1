#!/usr/bin/env bash
# Runs Sage's eval cases against the live models, from Google Cloud Shell.
#   curl -sL ".../sage-engine/deploy/cloud_shell_evals.sh" | bash -s [branch] [extra eval.run options]
# Uses your Cloud Shell login for Vertex AI and reads the Supabase key from Secret Manager, so
# knowledge_search hits the real library. Cases run with in-memory storage: no user data is touched.
# The scorecard is saved to sage_eval_runs; the full results stay in Cloud Shell under ~/sage-evals.
set -euo pipefail
BRANCH="${1:-main}"
shift || true
PROJECT=wellmate-i
REPO=https://github.com/castlesblackflag-collab/wellmate1
export SUPABASE_URL=https://ykuqamvykxltiajgjxki.supabase.co
export GCP_PROJECT_ID=$PROJECT
WORK="$HOME/sage-evals"
gcloud config set project "$PROJECT" -q >/dev/null 2>&1

# Cloud Shell's built-in login works for gcloud but not for the Claude SDK ("service account info
# is missing 'email'"), so hand the SDK a short-lived token from that same login (valid ~1 hour).
if ! VERTEX_ACCESS_TOKEN="$(gcloud auth print-access-token 2>/dev/null)" || [ -z "$VERTEX_ACCESS_TOKEN" ]; then
  echo "Cloud Shell is not logged in to Google right now. Restart Cloud Shell (the three-dot menu, then"
  echo "Restart) or run: gcloud auth login   ... then run this line again."
  exit 1
fi
export VERTEX_ACCESS_TOKEN

echo "== 1/3 Getting the code ($BRANCH)"
rm -rf "$WORK"
git clone -q --depth 1 -b "$BRANCH" "$REPO" "$WORK"
cd "$WORK/sage-engine"

echo "== 2/3 Installing Python 3.13 and packages"
pip install -q --user uv >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"
uv venv -q -p 3.13 .venv
uv pip install -q -p .venv/bin/python -r requirements.txt

echo "== 3/3 Running the evals (a few minutes; each case talks to the live model)"
export SUPABASE_SERVICE_KEY="$(gcloud secrets versions access latest --secret=SUPABASE_SERVICE_KEY --project "$PROJECT")"
.venv/bin/python -u -m evals.run --save --notes "Cloud Shell run of $BRANCH" "$@" 2>&1 | tee "$HOME/eval-run.txt"
echo "== Done. The scorecard is above and in ~/eval-run.txt"
