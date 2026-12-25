#!/usr/bin/env bash
# Fetches MCP Toolbox if needed, then serves the BigQuery tools it defines.
#
# The agent talks to this over HTTP at $TOOLBOX_URL/mcp — run this in one
# terminal and the agent (agents-cli playground, or fast_api_app.py) in
# another.
set -euo pipefail
cd "$(dirname "$0")/.."

# Update the version and the checksums together. The Linux checksum is the one in
# the release notes. The release notes list other checksums for macOS, probably
# from before Google signed those files. The ones below are of the signed files,
# whose signature by Google (team VR2RFB3KNR) was checked on 2026-12-25.
TOOLBOX_VERSION="1.12.0"
BIN="mcp-toolbox/bin/toolbox"

if [[ ! -x "$BIN" ]]; then
  case "$(uname -s)/$(uname -m)" in
    Linux/x86_64)
      PLATFORM="linux/amd64"
      SHA256="69c1b1a7a74dcd2442dd1281e97030a9b9913e2fb221bf31961f9b9ada000543"
      ;;
    Darwin/arm64)
      PLATFORM="darwin/arm64"
      SHA256="b146865ca1c590abae1b5d80fc0a2701f1f7f9537d16d5a263a9326b2856bd50"
      ;;
    Darwin/x86_64)
      PLATFORM="darwin/amd64"
      SHA256="9cbe96f1dd401971f4f47e60680015b5fe12ebe46b65f4d02faa7236aea73f97"
      ;;
    *)
      echo "No prebuilt MCP Toolbox binary for $(uname -s)/$(uname -m)." >&2
      echo "Run it from a container instead: see mcp-toolbox.dev/how-to/build/." >&2
      exit 1
      ;;
  esac
  echo "Fetching MCP Toolbox v${TOOLBOX_VERSION} (${PLATFORM})..."
  mkdir -p mcp-toolbox/bin
  curl -fsSL -o "$BIN.download" \
    "https://storage.googleapis.com/mcp-toolbox-for-databases/v${TOOLBOX_VERSION}/${PLATFORM}/toolbox"
  # macOS has shasum, and not every Linux does.
  if command -v sha256sum >/dev/null; then
    ACTUAL=$(sha256sum "$BIN.download" | cut -d ' ' -f 1)
  else
    ACTUAL=$(shasum -a 256 "$BIN.download" | cut -d ' ' -f 1)
  fi
  if [[ "$ACTUAL" != "$SHA256" ]]; then
    rm -f "$BIN.download"
    echo "The downloaded MCP Toolbox does not match its checksum. Not running it." >&2
    exit 1
  fi
  chmod +x "$BIN.download"
  mv "$BIN.download" "$BIN"
fi

set -a
[[ -f .env ]] && source .env
set +a

: "${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT in .env}"
export BIGQUERY_LOCATION="${BIGQUERY_LOCATION:-us-central1}"

# The toolbox uses your own Google Cloud login. Without these limits, any website
# open in your browser could call it.
exec "$BIN" --config mcp-toolbox/tools.yaml --port 5000 \
  --allowed-hosts localhost,127.0.0.1 --allowed-origins http://localhost:5000
