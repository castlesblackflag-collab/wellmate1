#!/usr/bin/env bash
# One-time setup: lets the "Sage evals" GitHub workflow use Gemini and search the library.
# Run once in Google Cloud Shell. Safe to re-run. No key is created or stored anywhere: Google
# trusts one workflow file in one repository and hands it access that expires within the hour.
#
# What it creates:
#   - a service account, sage-evals, that can call Vertex AI and read one secret (nothing else)
#   - a trust rule that only .github/workflows/sage-evals.yml in castlesblackflag-collab/wellmate1 meets
# To undo it: gcloud iam service-accounts delete sage-evals@wellmate-i.iam.gserviceaccount.com
set -euo pipefail
PROJECT=wellmate-i
NUMBER=729651741048
REPO=castlesblackflag-collab/wellmate1
REPO_ID=1168515197 # GitHub's permanent id, so a renamed or recreated repo can't inherit access
SA="sage-evals@${PROJECT}.iam.gserviceaccount.com"
gcloud config set project "$PROJECT" -q >/dev/null 2>&1

echo "== 1/4 Turning on the sign-in services"
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  secretmanager.googleapis.com aiplatform.googleapis.com -q

echo "== 2/4 The sage-evals account"
gcloud iam service-accounts describe "$SA" >/dev/null 2>&1 \
  || { gcloud iam service-accounts create sage-evals --display-name="Sage evals (GitHub)" -q; sleep 15; }
gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" \
  --role=roles/aiplatform.user --condition=None -q >/dev/null
gcloud secrets add-iam-policy-binding SUPABASE_SERVICE_KEY --member="serviceAccount:$SA" \
  --role=roles/secretmanager.secretAccessor -q >/dev/null

echo "== 3/4 Trusting the GitHub workflow"
gcloud iam workload-identity-pools describe github --location=global >/dev/null 2>&1 \
  || gcloud iam workload-identity-pools create github --location=global --display-name="GitHub Actions" -q
MAPPING="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
CONDITION="assertion.repository_id == '${REPO_ID}' && assertion.job_workflow_ref.startsWith('${REPO}/.github/workflows/sage-evals.yml@')"
if gcloud iam workload-identity-pools providers describe wellmate1 --location=global \
     --workload-identity-pool=github >/dev/null 2>&1; then ACTION=update-oidc; else ACTION=create-oidc; fi
gcloud iam workload-identity-pools providers "$ACTION" wellmate1 --location=global \
  --workload-identity-pool=github --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="$MAPPING" --attribute-condition="$CONDITION" -q

echo "== 4/4 Connecting the two"
gcloud iam service-accounts add-iam-policy-binding "$SA" --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository_id/${REPO_ID}" \
  -q >/dev/null
echo "== Done. Evals can now run from GitHub (allow about 5 minutes for Google to catch up)."
