<#
  setup-foundry-agent.ps1  -  azd postdeploy hook (Windows / PowerShell).

  Runs AFTER the Function App code is deployed, so the agent's /ask OpenAPI tool
  points at a live endpoint and the index is already populated (postprovision).

  Creates the Foundry "Supply Chain Assistant" agent (Capability 1) by:
    1. Reading azd outputs (injected as AZURE_* env vars).
    2. Fetching the Function key so the agent can call /ask.
    3. Running agent/setup_agent.py with a dedicated venv.

  Keyless to Azure (your az/azd identity); the Function key is the only inbound
  credential. Set DEPLOY_FOUNDRY_AGENT=false to skip.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

if ($env:AZURE_AI_FOUNDRY_DEPLOYED -ne "true") {
    Write-Host "==> Foundry not deployed (deployFoundry=false); skipping agent setup."
    exit 0
}
if ($env:DEPLOY_FOUNDRY_AGENT -eq "false") {
    Write-Host "==> DEPLOY_FOUNDRY_AGENT=false; skipping agent setup."
    exit 0
}

# Derive the Function App name from its hostname (e.g. func-sc-xxx.azurewebsites.net).
$apiHost = ($env:SERVICE_API_ENDPOINT -replace '^https?://', '').TrimEnd('/')
$appName = ($apiHost -split '\.')[0]
$rg = $env:AZURE_RESOURCE_GROUP

Write-Host "==> Fetching Function key for '$appName'..."
$functionKey = az functionapp keys list -g $rg -n $appName --query "functionKeys.default" -o tsv 2>$null
if ([string]::IsNullOrWhiteSpace($functionKey)) {
    Write-Warning "Could not read Function key; the /ask tool will be skipped (AI Search tool still works)."
}
$env:FUNCTION_KEY = $functionKey

Write-Host "==> Preparing Foundry agent virtual environment..."
$venv = Join-Path $root ".venv-agent"
if (-not (Test-Path $venv)) { python -m venv $venv }
$py = Join-Path $venv "Scripts/python.exe"

& $py -m pip install --quiet --upgrade pip
& $py -m pip install --quiet -r (Join-Path $root "agent/requirements.txt")

Write-Host "==> Creating/updating the Foundry agent..."
& $py (Join-Path $root "agent/setup_agent.py")
if ($LASTEXITCODE -ne 0) { throw "Foundry agent setup failed with exit code $LASTEXITCODE" }

Write-Host "==> Foundry agent ready. Chat with it: python agent/chat_agent.py"
