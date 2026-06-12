#!/usr/bin/env bash
#
# ingest.sh  -  azd postprovision hook (Linux / macOS).
#
# Creates a local Python virtual environment for the ingestion pipeline, installs
# dependencies, and runs the end-to-end ingestion against the just-provisioned
# Azure resources. azd injects all AZURE_* outputs as environment variables.
#
# Authentication is keyless: relies on your `az login` / azd identity
# (DefaultAzureCredential) plus the RBAC roles in infra/modules/rbac.bicep.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv-ingest"

echo "==> Preparing ingestion virtual environment..."
if [ ! -d "$VENV" ]; then
  python3 -m venv "$VENV"
fi
PY="$VENV/bin/python"

"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -r "$ROOT/data/requirements.txt"
"$PY" -m pip install --quiet -r "$ROOT/ingestion/requirements.txt"

echo "==> Running end-to-end ingestion (this can take a few minutes)..."
"$PY" "$ROOT/ingestion/run_ingestion.py"

echo "==> Ingestion complete."
