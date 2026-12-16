#!/usr/bin/env bash
# Create the Model Armor template the ScreeningPlugin calls. Safe to re-run.
set -uo pipefail
PROJECT="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
TEMPLATE="${MODEL_ARMOR_TEMPLATE:-shields-up-armor}"

gcloud services enable modelarmor.googleapis.com --project="$PROJECT"
if gcloud model-armor templates describe "$TEMPLATE" --project="$PROJECT" --location="$REGION" &>/dev/null; then
  echo "Template $TEMPLATE already exists."
  exit 0
fi
for LEVEL in high HIGH; do
  gcloud model-armor templates create "$TEMPLATE" \
    --project="$PROJECT" --location="$REGION" \
    --pi-and-jailbreak-filter-settings-enforcement=enabled \
    --pi-and-jailbreak-filter-settings-confidence-level="$LEVEL" \
    --malicious-uri-filter-settings-enforcement=enabled && exit 0
done
echo "Template creation failed. The agent still runs on the deterministic guards." >&2
exit 0
