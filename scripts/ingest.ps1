<#
  ingest.ps1  -  azd postprovision hook (Windows / PowerShell).

  Creates a local Python virtual environment for the ingestion pipeline, installs
  dependencies, and runs the end-to-end ingestion against the just-provisioned
  Azure resources. azd injects all AZURE_* outputs as environment variables, so
  no secrets or endpoints are hard-coded.

  Authentication is keyless: the script relies on your `az login` / azd identity
  (DefaultAzureCredential) plus the RBAC roles granted in infra/modules/rbac.bicep.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "==> Preparing ingestion virtual environment..."
$venv = Join-Path $root ".venv-ingest"
if (-not (Test-Path $venv)) {
    python -m venv $venv
}
$py = Join-Path $venv "Scripts/python.exe"

& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet -r (Join-Path $root "data/requirements.txt")
& $py -m pip install --quiet -r (Join-Path $root "ingestion/requirements.txt")

Write-Host "==> Running end-to-end ingestion (this can take a few minutes)..."
& $py (Join-Path $root "ingestion/run_ingestion.py")
if ($LASTEXITCODE -ne 0) { throw "Ingestion failed with exit code $LASTEXITCODE" }

Write-Host "==> Ingestion complete."
