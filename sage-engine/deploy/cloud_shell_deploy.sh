#!/usr/bin/env bash
# Deploys (or redeploys) the Sage engine to Cloud Run, from Google Cloud Shell.
#
#   curl -sL https://raw.githubusercontent.com/castlesblackflag-collab/wellmate1/main/sage-engine/deploy/cloud_shell_deploy.sh | bash
#
# Optional: pass the library passphrase (`| bash -s <passphrase>`) to bake the knowledge library
# file into the image. The service then loads it into Supabase by itself, a slice every
# 10 minutes, with no tab to keep open (engine/library_job.py).
#
# Safe to run again: every step checks what already exists. It deploys whatever is on `main`.
# Chat stays off (CHAT_ENABLED is not set), so this puts the engine online without letting
# anyone talk to Sage yet. Ends by printing /health and /ready.
set -euo pipefail

PROJECT=wellmate-i
REGION=us-central1
SERVICE=sage-engine
ENGINE_SA="sage-engine@${PROJECT}.iam.gserviceaccount.com"
SCHED_SA_NAME=sage-scheduler
SCHED_SA="${SCHED_SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
SECRET=SUPABASE_SERVICE_KEY
SUPABASE_URL=https://ykuqamvykxltiajgjxki.supabase.co
REPO=https://github.com/castlesblackflag-collab/wellmate1
WORK="$HOME/sage-deploy"
LIBRARY_PASS="${1:-}"
LIBRARY_ENC=https://raw.githubusercontent.com/castlesblackflag-collab/wellmate1/castle/library-transfer/transfer/library.enc
LIBRARY_SHA=11293fb510f227f914896770def1d49c05fc00d6e887f143b105e960678b8543

step() { echo; echo "== $*"; }
gcloud config set project "$PROJECT" -q >/dev/null 2>&1

step "1/7 Turning on the Google services the engine needs"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com aiplatform.googleapis.com cloudscheduler.googleapis.com -q

step "2/7 Checking the service account and the Supabase secret"
gcloud iam service-accounts describe "$ENGINE_SA" >/dev/null 2>&1 \
  || { echo "STOP: service account $ENGINE_SA not found."; exit 2; }
gcloud secrets describe "$SECRET" >/dev/null 2>&1 \
  || { echo "STOP: secret $SECRET not found in Secret Manager."; exit 2; }
echo "Both found."
# Source deploys build with the project's default compute account; new projects sometimes
# don't give it the build role yet.
NUM=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:${NUM}-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder -q --condition=None >/dev/null 2>&1 \
  || echo "(Couldn't grant the build role; continuing. If the build fails with a permission error, this is why.)"

step "3/7 Getting the latest code from main"
rm -rf "$WORK"
git clone -q --depth 1 -b main "$REPO" "$WORK"
[ -d "$WORK/sage-engine" ] || { echo "STOP: the main branch has no sage-engine folder."; exit 2; }
echo "Deploying commit $(git -C "$WORK" rev-parse --short HEAD)"
if [ -n "$LIBRARY_PASS" ]; then
  mkdir -p "$WORK/sage-engine/data/working"
  LIB="$WORK/sage-engine/data/working/library.jsonl.gz"
  curl -sfL "$LIBRARY_ENC" -o /tmp/library.enc
  openssl enc -d -aes-256-cbc -pbkdf2 -in /tmp/library.enc -out "$LIB" -pass "pass:$LIBRARY_PASS"
  echo "$LIBRARY_SHA  $LIB" | sha256sum -c - >/dev/null || { echo "STOP: the library file didn't unlock correctly."; exit 2; }
  echo "Including the knowledge library file."
fi

step "4/7 Building and deploying (5 to 10 minutes the first time)"
if ! gcloud run deploy "$SERVICE" --source "$WORK/sage-engine" --region "$REGION" \
  --service-account "$ENGINE_SA" \
  --set-env-vars "ENVIRONMENT=production,GCP_PROJECT_ID=${PROJECT},FIREBASE_PROJECT_ID=${PROJECT},SUPABASE_URL=${SUPABASE_URL},MODEL_REGION=us" \
  --set-secrets "SUPABASE_SERVICE_KEY=${SECRET}:latest" \
  --timeout 600 --memory 1Gi \
  --no-allow-unauthenticated -q; then
  echo
  echo "== The deploy failed. Here is the end of the most recent build log:"
  BUILD=$(gcloud builds list --region "$REGION" --limit 1 --format='value(id)' 2>/dev/null || true)
  [ -z "$BUILD" ] && BUILD=$(gcloud builds list --limit 1 --format='value(id)' 2>/dev/null || true)
  if [ -n "$BUILD" ]; then
    { gcloud builds log "$BUILD" --region "$REGION" 2>/dev/null || gcloud builds log "$BUILD" 2>/dev/null; } | grep -v '^\s*$' | tail -60
  else
    echo "(Couldn't find the build. Open Cloud Build > History in the console.)"
  fi
  echo
  echo "== Copy everything from '== 4/7' down and send it to Claude."
  exit 1
fi
URL=$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')
echo "Service URL: $URL"
# The app signs people in itself (Firebase), so Cloud Run lets requests through.
if gcloud run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
     --member=allUsers --role=roles/run.invoker -q >/dev/null 2>&1; then
  PUBLIC=yes
else
  PUBLIC=no
  echo "NOTE: an organization policy blocked public access. The service is up but only reachable"
  echo "      by signed-in Google accounts. Tell Claude; it needs a policy change in the console."
fi

step "5/7 Setting up the background job account"
gcloud iam service-accounts describe "$SCHED_SA" >/dev/null 2>&1 \
  || gcloud iam service-accounts create "$SCHED_SA_NAME" --display-name="Sage background jobs" -q
gcloud run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member="serviceAccount:${SCHED_SA}" --role=roles/run.invoker -q >/dev/null
gcloud run services update "$SERVICE" --region "$REGION" \
  --update-env-vars "JOB_AUDIENCE=${URL},JOB_INVOKER_EMAIL=${SCHED_SA}" -q >/dev/null
echo "Done."

step "6/7 Scheduling the background jobs"
JOB_ARGS=(--location "$REGION" --schedule "*/15 * * * *" --time-zone "Etc/UTC"
  --uri "${URL}/internal/jobs/close-idle" --http-method POST
  --oidc-service-account-email "$SCHED_SA" --oidc-token-audience "$URL" -q)
if gcloud scheduler jobs describe sage-close-idle --location "$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http sage-close-idle "${JOB_ARGS[@]}" >/dev/null
else
  gcloud scheduler jobs create http sage-close-idle "${JOB_ARGS[@]}" >/dev/null
fi
echo "Done."

# Loads the knowledge library a slice at a time; returns "complete" quickly once it's all in.
LIB_ARGS=(--location "$REGION" --schedule "*/10 * * * *" --time-zone "Etc/UTC"
  --uri "${URL}/internal/jobs/load-library" --http-method POST --attempt-deadline 600s
  --oidc-service-account-email "$SCHED_SA" --oidc-token-audience "$URL" -q)
if gcloud scheduler jobs describe sage-load-library --location "$REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http sage-load-library "${LIB_ARGS[@]}" >/dev/null
else
  gcloud scheduler jobs create http sage-load-library "${LIB_ARGS[@]}" >/dev/null
fi
gcloud scheduler jobs run sage-load-library --location "$REGION" -q >/dev/null 2>&1 || true
echo "Library loading job scheduled every 10 minutes (first run started now)."

step "7/7 Checking the engine"
if [ "$PUBLIC" = yes ]; then CURL=(curl -s --max-time 30); else
  CURL=(curl -s --max-time 30 -H "Authorization: Bearer $(gcloud auth print-identity-token)"); fi
echo "--- /health"; "${CURL[@]}" "$URL/health"; echo
echo "--- /ready";  "${CURL[@]}" "$URL/ready"; echo
echo
echo "== Done. Copy everything from '== 4/7' down and send it to Claude."
