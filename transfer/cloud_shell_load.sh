#!/usr/bin/env bash
# One-time loader for Google Cloud Shell. Usage: bash cloud_shell_load.sh <passphrase>
# Reads the Supabase service key from Secret Manager (never printed), loads the
# knowledge library into sagev2, then runs the live check. Safe to re-run.
set -euo pipefail
PASS="${1:?passphrase missing}"
PROJECT=wellmate-i
export SUPABASE_URL=https://ykuqamvykxltiajgjxki.supabase.co
export GCP_PROJECT_ID=$PROJECT
WORK="$HOME/sage-load"

echo "== 1/6 Getting the code"
rm -rf "$WORK"
git clone -q --depth 1 -b castle/library-transfer https://github.com/castlesblackflag-collab/wellmate1 "$WORK"
cd "$WORK/sage-engine"

echo "== 2/6 Unlocking the library file"
mkdir -p data/working
openssl enc -d -aes-256-cbc -pbkdf2 -in ../transfer/library.enc -out data/working/library.jsonl.gz -pass "pass:$PASS"
echo "11293fb510f227f914896770def1d49c05fc00d6e887f143b105e960678b8543  data/working/library.jsonl.gz" | sha256sum -c -

echo "== 3/6 Installing Python 3.12 and packages (a few minutes)"
pip install -q --user uv >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"
uv venv -q -p 3.12 .venv
uv pip install -q -p .venv/bin/python -r requirements.txt
PY=.venv/bin/python

echo "== 4/6 Reading the Supabase service key from Secret Manager"
gcloud config set project "$PROJECT" -q >/dev/null 2>&1
mapfile -t CANDS < <(gcloud secrets list --project "$PROJECT" --format="value(name)" | grep -i supabase || true)
echo "Supabase secrets found: ${CANDS[*]:-none}"
SECRET=""
for c in "${CANDS[@]}"; do [[ "${c,,}" == *service* || "${c,,}" == *secret* ]] && SECRET="$c" && break; done
[[ -z "$SECRET" && ${#CANDS[@]} -eq 1 ]] && SECRET="${CANDS[0]}"
[[ -z "$SECRET" ]] && { echo "STOP: could not tell which secret holds the service key. Copy this output back to Claude."; exit 2; }
echo "Using secret: $SECRET"
export SUPABASE_SERVICE_KEY="$(gcloud secrets versions access latest --secret="$SECRET" --project "$PROJECT")"
case "$SUPABASE_SERVICE_KEY" in sb_publishable_*) echo "STOP: that secret holds the publishable key, not the service/secret key."; exit 2;; esac

echo "== 5/6 Checking the database, then loading the library"
$PY -m scripts.live_check --no-models || echo "(live check reported problems above; trying the load anyway)"
$PY -m data.load_library --file data/working/library.jsonl.gz

echo "== 6/6 Full live check"
$PY -m scripts.live_check || true
echo "== Done. Copy everything above back to Claude."
