#!/usr/bin/env bash
# Loads (or finishes loading) the knowledge library into Supabase, from Google Cloud Shell.
#   curl -sL ".../sage-engine/deploy/cloud_shell_load_library.sh" | bash -s <passphrase>
# Resumable: passages already in Supabase are skipped and never paid for twice.
set -euo pipefail
PASS="${1:?passphrase missing}"
PROJECT=wellmate-i
REPO=https://github.com/castlesblackflag-collab/wellmate1
export SUPABASE_URL=https://ykuqamvykxltiajgjxki.supabase.co
export GCP_PROJECT_ID=$PROJECT
WORK="$HOME/sage-load"
gcloud config set project "$PROJECT" -q >/dev/null 2>&1

echo "== 1/4 Getting the code and the library file"
rm -rf "$WORK"
git clone -q --depth 1 -b main "$REPO" "$WORK"
cd "$WORK/sage-engine"
mkdir -p data/working
curl -sfL "https://raw.githubusercontent.com/castlesblackflag-collab/wellmate1/castle/library-transfer/transfer/library.enc" -o /tmp/library.enc
openssl enc -d -aes-256-cbc -pbkdf2 -in /tmp/library.enc -out data/working/library.jsonl.gz -pass "pass:$PASS"
echo "11293fb510f227f914896770def1d49c05fc00d6e887f143b105e960678b8543  data/working/library.jsonl.gz" | sha256sum -c -

echo "== 2/4 Installing Python 3.13 and packages"
pip install -q --user uv >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"
uv venv -q -p 3.13 .venv
uv pip install -q -p .venv/bin/python -r requirements.txt
PY=.venv/bin/python

echo "== 3/4 Loading (keep this tab open; it prints progress every 500 passages)"
export SUPABASE_SERVICE_KEY="$(gcloud secrets versions access latest --secret=SUPABASE_SERVICE_KEY --project "$PROJECT")"
$PY -m data.load_library --file data/working/library.jsonl.gz || echo "(load stopped early; run this same line again to continue)"

echo "== 4/4 Checking"
$PY -m scripts.live_check --no-models || true
echo "== Done. Copy the last 25 lines to Claude."
