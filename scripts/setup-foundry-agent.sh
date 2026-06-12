#!/usr/bin/env bash
#
# setup-foundry-agent.sh  -  azd postdeploy hook (Linux / macOS).
#
# Runs AFTER the Function App code is deployed, so the agent's /ask OpenAPI tool
# points at a live endpoint and the index is already populated (postprovision).
#
# Creates the Foundry "Supply Chain Assistant" agent (Capability 1):
#   1. Reads azd outputs (injected as AZURE_* env vars).
#   2. Fetches the Function key so the agent can call /ask.
#   3. Runs agent/setup_agent.py with a dedicated venv.
#
# Keyless to Azure (your az/azd identity); the Function key is the only inbound
# credential. Set DEPLOY_FOUNDRY_AGENT=false to skip.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ "${AZURE_AI_FOUNDRY_DEPLOYED:-}" != "true" ]; then
  echo "==> Foundry not deployed (deployFoundry=false); skipping agent setup."
  exit 0
fi
if [ "${DEPLOY_FOUNDRY_AGENT:-}" = "false" ]; then
  echo "==> DEPLOY_FOUNDRY_AGENT=false; skipping agent setup."
  exit 0
fi

# Derive the Function App name from its hostname (e.g. func-sc-xxx.azurewebsites.net).
API_HOST="$(echo "${SERVICE_API_ENDPOINT:-}" | sed -E 's#^https?://##' | sed 's#/$##')"
APP_NAME="${API_HOST%%.*}"

echo "==> Fetching Function key for '$APP_NAME'..."
FUNCTION_KEY="$(az functionapp keys list -g "$AZURE_RESOURCE_GROUP" -n "$APP_NAME" --query "functionKeys.default" -o tsv 2>/dev/null || true)"
if [ -z "$FUNCTION_KEY" ]; then
  echo "WARNING: could not read Function key; the /ask tool will be skipped (AI Search tool still works)." >&2
fi
export FUNCTION_KEY

echo "==> Preparing Foundry agent virtual environment..."
VENV="$ROOT/.venv-agent"
if [ ! -d "$VENV" ]; then
  python3 -m venv "$VENV"
fi
PY="$VENV/bin/python"

"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -r "$ROOT/agent/requirements.txt"

echo "==> Creating/updating the Foundry agent..."
"$PY" "$ROOT/agent/setup_agent.py"

echo "==> Foundry agent ready. Chat with it: python agent/chat_agent.py"
