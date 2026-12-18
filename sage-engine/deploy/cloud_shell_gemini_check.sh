#!/usr/bin/env bash
# Checks which Gemini models answer, from which locations, using Sage's own Gemini code.
# Paste into Google Cloud Shell:
#   curl -sL ".../sage-engine/deploy/cloud_shell_gemini_check.sh" | bash -s [branch]
# Each request costs a fraction of a cent. No user data is involved.
set -euo pipefail
BRANCH="${1:-main}"
shift || true
PROJECT=wellmate-i
REPO=https://github.com/castlesblackflag-collab/wellmate1
WORK="$HOME/sage-gemini-check"
gcloud config set project "$PROJECT" -q >/dev/null 2>&1
export GCP_PROJECT_ID=$PROJECT
# Cloud Shell's built-in login fails in Google's Python SDKs, so pass a short-lived token (~1 hour).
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

echo "== 3/3 Asking each Gemini model for one word"
.venv/bin/python -u -m scripts.gemini_check "$@" 2>&1 | tee "$HOME/gemini-check.txt" || true
echo "== Done. Results are above and in ~/gemini-check.txt"
