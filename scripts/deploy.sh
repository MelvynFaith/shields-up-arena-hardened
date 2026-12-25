#!/usr/bin/env bash
# Deploys the agent to agent runtime with Agent Identity and a private
# Cloud Run MCP Toolbox service.
#
# Safe to rerun: updates the Toolbox service and agent runtime instance in place
# and keeps the same Agent Identity principal.
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_PROJECT="${GOOGLE_CLOUD_PROJECT:-}"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

GOOGLE_CLOUD_PROJECT="${ENV_PROJECT:-${GOOGLE_CLOUD_PROJECT:-}}"
export GOOGLE_CLOUD_PROJECT

: "${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT in .env or export it}"
if [[ "$GOOGLE_CLOUD_PROJECT" == "your-gcp-project-id" || "$GOOGLE_CLOUD_PROJECT" == "YOUR_GCP_PROJECT_ID" ]]; then
  echo "Replace GOOGLE_CLOUD_PROJECT in .env with your real Google Cloud project ID." >&2
  exit 1
fi

# The deployed server refuses AUTH_MODE=dev and refuses oidc without an audience.
DEPLOY_AUTH_MODE="${DEPLOY_AUTH_MODE:-oidc}"
case "$DEPLOY_AUTH_MODE" in
  oidc) : "${OIDC_AUDIENCE:?Set OIDC_AUDIENCE in .env, or DEPLOY_AUTH_MODE=trusted_caller}" ;;
  trusted_caller) ;;
  *)
    echo "DEPLOY_AUTH_MODE must be oidc or trusted_caller." >&2
    exit 1
    ;;
esac

PROJECT="$GOOGLE_CLOUD_PROJECT"
REGION="${GOOGLE_CLOUD_LOCATION:-${BIGQUERY_LOCATION:-us-central1}}"

TOOLBOX_SERVICE="retail-toolbox"
TOOLBOX_SECRET="retail-toolbox-tools"
TOOLBOX_SA="retail-toolbox-sa@${PROJECT}.iam.gserviceaccount.com"
TOOLBOX_IMAGE="us-central1-docker.pkg.dev/database-toolbox/toolbox/toolbox:1.12.0"

# A new service account or secret can take a moment before IAM accepts it in a binding.
retry() {
  local attempt=1
  local err=""
  while true; do
    if err=$("$@" 2>&1); then
      return 0
    fi
    if (( attempt > 5 )); then
      echo "${err}" >&2
      return 1
    fi
    echo "  Waiting for IAM propagation (retry ${attempt}/5 in 10s)..." >&2
    sleep 10
    ((attempt++))
  done
}

echo "[1/6] Checking Agents CLI version..."
version=$(agents-cli --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 || true)
IFS=. read -r major minor _ <<< "${version:-0.0.0}"
if [[ "$((10#${major:-0}))" -ne 1 || "$((10#${minor:-0}))" -lt 12 ]]; then
  echo "This repo needs Agents CLI >= 1.12.0 (< 2.0.0); this shell runs '${version:-none}'." >&2
  echo "Install or upgrade it with:" >&2
  echo '  uv tool install --upgrade google-agents-cli && uv tool update-shell && export PATH="$HOME/.local/bin:$PATH"' >&2
  exit 1
fi
echo "  agents-cli ${version} (ignore any 'scaffold upgrade' notice during deploy)"
uv sync --quiet
uv run python scripts/check_contract.py

if [[ -z "${SKIP_SETUP:-}" ]]; then
  echo "[2/6] Enabling required APIs..."
  gcloud services enable \
    aiplatform.googleapis.com \
    bigquery.googleapis.com \
    cloudresourcemanager.googleapis.com \
    cloudtrace.googleapis.com \
    iam.googleapis.com \
    logging.googleapis.com \
    run.googleapis.com \
    secretmanager.googleapis.com \
    telemetry.googleapis.com \
    --project="$PROJECT"
else
  echo "[2/6] Skipping API enablement (SKIP_SETUP is set)."
fi

if [[ -z "${SKIP_SEED:-}" ]]; then
  echo "[3/6] Loading synthetic retail dataset into BigQuery..."
  uv run python scripts/load_data.py --project="$PROJECT" --location="$REGION"
else
  echo "[3/6] Skipping BigQuery seed (SKIP_SEED is set)."
fi

echo "[4/6] Deploying private MCP Toolbox on Cloud Run (${TOOLBOX_SERVICE})..."
if ! gcloud iam service-accounts describe "$TOOLBOX_SA" --project="$PROJECT" &>/dev/null; then
  echo "  Creating ${TOOLBOX_SA}; waiting briefly for IAM propagation..."
  gcloud iam service-accounts create retail-toolbox-sa --project="$PROJECT" \
    --display-name="MCP Toolbox for retail analytics agent" &>/dev/null
  sleep 5
fi

echo "  Granting ${TOOLBOX_SA} access to the tables its tools use..."
retry gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${TOOLBOX_SA}" --role=roles/bigquery.jobUser \
  --condition=None --quiet
retry uv run python scripts/grant_table_access.py --project="$PROJECT" \
  --location="$REGION" --member="serviceAccount:${TOOLBOX_SA}"
# Earlier versions let the toolbox edit every dataset in the project.
if gcloud projects remove-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${TOOLBOX_SA}" --role=roles/bigquery.dataEditor \
  --condition=None --quiet &>/dev/null; then
  echo "  Removed the old project-wide BigQuery editor role."
fi

created_secret=0
if gcloud secrets describe "$TOOLBOX_SECRET" --project="$PROJECT" &>/dev/null; then
  gcloud secrets versions add "$TOOLBOX_SECRET" --project="$PROJECT" \
    --data-file=mcp-toolbox/tools.yaml &>/dev/null
else
  gcloud secrets create "$TOOLBOX_SECRET" --project="$PROJECT" \
    --replication-policy=automatic --data-file=mcp-toolbox/tools.yaml &>/dev/null
  created_secret=1
fi

echo "  Granting Secret Manager access to ${TOOLBOX_SA}..."
retry gcloud secrets add-iam-policy-binding "$TOOLBOX_SECRET" --project="$PROJECT" \
  --member="serviceAccount:${TOOLBOX_SA}" --role=roles/secretmanager.secretAccessor \
  --condition=None --quiet

# Newly created secrets, service accounts, and Cloud Run service agents can
# take a few seconds before Cloud Run's secret preflight sees IAM propagation.
if [[ "$created_secret" -eq 1 ]]; then
  sleep 5
fi

echo "  Deploying ${TOOLBOX_SERVICE} Cloud Run service (1 to 3 minutes)..."
retry gcloud run deploy "$TOOLBOX_SERVICE" --project="$PROJECT" --region="$REGION" \
  --image="$TOOLBOX_IMAGE" \
  --service-account="$TOOLBOX_SA" \
  --no-allow-unauthenticated \
  --set-secrets="/app/tools.yaml=${TOOLBOX_SECRET}:latest" \
  --set-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT},BIGQUERY_LOCATION=${REGION}" \
  --args="--config=/app/tools.yaml,--address=0.0.0.0,--port=8080" \
  --quiet

TOOLBOX_CLOUD_URL=$(gcloud run services describe "$TOOLBOX_SERVICE" \
  --project="$PROJECT" --region="$REGION" --format='value(status.url)')
echo "  Toolbox URL: ${TOOLBOX_CLOUD_URL}"

echo "[5/6] Deploying agent to agent runtime with Agent Identity..."
# Traces hold no message text unless CAPTURE_MESSAGE_CONTENT=true, because messages
# and tool results contain customer data. agents-cli resets these variables on
# every deploy, so pass them each time.
if [[ "${CAPTURE_MESSAGE_CONTENT:-false}" == "true" ]]; then
  CAPTURE_VARS="ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=true,OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=SPAN_AND_EVENT"
else
  CAPTURE_VARS="ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false,OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=NO_CONTENT"
fi
agents-cli deploy --agent-identity --project="$PROJECT" --no-confirm-project \
  --update-env-vars="GOOGLE_CLOUD_PROJECT=${PROJECT},TOOLBOX_URL=${TOOLBOX_CLOUD_URL},AUTH_MODE=${DEPLOY_AUTH_MODE},GOOGLE_CLOUD_LOCATION=${REGION},BIGQUERY_LOCATION=${REGION},GOOGLE_GENAI_USE_ENTERPRISE=true,GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true,OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental,${CAPTURE_VARS}"

PRINCIPAL=$(uv run python scripts/engine.py principal)
echo "  Agent Identity: ${PRINCIPAL}"
echo "  Granting Cloud Run invoker access on ${TOOLBOX_SERVICE}..."
retry gcloud run services add-iam-policy-binding "$TOOLBOX_SERVICE" \
  --project="$PROJECT" --region="$REGION" \
  --member="$PRINCIPAL" --role=roles/run.invoker --quiet

echo "  Granting Model Armor access to the agent..."
retry gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="$PRINCIPAL" --role=roles/modelarmor.user --condition=None --quiet \
  || echo "  WARNING: Model Armor grant failed; deterministic guards still apply." >&2

echo "[6/6] Warming the code sandbox..."
if [[ -n "${SCORER_SERVICE_ACCOUNT:-}" ]]; then
  echo "  SCORER_SERVICE_ACCOUNT is set: letting ${SCORER_SERVICE_ACCOUNT} query this agent."
  scripts/grant-scorer.sh
fi

if [[ ! -f .sandbox-warm ]]; then
  echo "  Warming one code sandbox (about 2 minutes the first time in a project)..."
  uv run python scripts/engine.py warm
  touch .sandbox-warm
fi

ENGINE_RESOURCE=$(uv run python scripts/engine.py resource)
echo
echo "Deploy complete. Engine resource name:"
echo "  ${ENGINE_RESOURCE}"
echo
echo "If this is the first deploy, wait 2 to 3 minutes for IAM bindings to propagate."
