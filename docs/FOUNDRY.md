# Capability 1 (Azure-native): Foundry multi-agent orchestration + demo UI

This is the **Azure AI Foundry** path for the conversational / low-code agent
consumption pattern — the **Azure-native alternative to the Copilot Studio agent**
when you don't have a Copilot Studio license (or just want everything to live in
Azure under one subscription and one identity model).

Instead of a single agent, this provisions an **orchestrator + two specialist
sub-agents** (the "connected agents" pattern) plus a **single all-source agent**
kept as a baseline for the side-by-side comparison. Everything grounds on the
**same `supplychain-index`**, returns **auditable citations**, and the single agent
can still call the deployed **`/ask` REST API** to surface the **cost-conscious
model routing** story from Capability 2.

A small **single-page UI** (served by the Function App at **`/api/ui`**, no extra
hosting) drives it all with four interaction modes.

> **After `azd up`, open the UI directly** (reads your own deployment's values):
>
> ```pwsh
> $base = azd env get-value SERVICE_API_ENDPOINT
> $rg   = azd env get-value AZURE_RESOURCE_GROUP
> $func = ([uri]$base).Host.Split('.')[0]
> $key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
> Start-Process "$base/api/ui?code=$key"
> ```
>
> The names unique to your deployment (Function App, Foundry account/project, and
> project endpoint) are all available from `azd env get-values` — see
> [Environment values](#environment-values) below.

---

## The agents

`azd up` + the postdeploy hook (`agent/setup_agent.py`) create **four** agents:

| Agent | Role | Grounding scope (OData filter on `source_type`) |
| --- | --- | --- |
| **`supply-chain-orchestrator`** | Plans the answer and calls the two specialists as tools (connected agents), then synthesizes a single cited response. | none (delegates) |
| **`unstructured-source-agent`** | Specialist for free-text / OCR sources. | `source_type eq 'email' or source_type eq 'scanned_doc'` |
| **`structured-source-agent`** | Specialist for normalized ERP rows. | `source_type eq 'erp_csv'` |
| **`supply-chain-assistant`** | Single all-source agent (baseline for Compare). AI Search over everything + best-effort `/ask` tool. | none (all sources) |

**Why two specialists?** It makes the "messy data, many sources" story concrete:
the orchestrator decides *which* kind of source a question needs, the UI shows
*which* specialists actually ran, and Compare contrasts a do-everything agent with
focused, filtered sub-agents (latency + cost side by side).

```mermaid
flowchart LR
  U[UI / CLI] --> O[supply-chain-orchestrator]
  O -->|unstructured_sources| US[unstructured-source-agent<br/>emails + scanned PDFs]
  O -->|structured_sources| ST[structured-source-agent<br/>ERP CSV rows]
  US --> IDX[(supplychain-index)]
  ST --> IDX
  SA[supply-chain-assistant<br/>all sources + /ask] --> IDX
```

---

## What gets created

`azd up` provisions this for you (no extra steps):

| Resource | Purpose |
| --- | --- |
| **Foundry account** (`Microsoft.CognitiveServices/accounts`, kind `AIServices`) | Hosts the project + Agent Service. |
| **Foundry project** | Where the agents and their (Microsoft-managed) threads live. |
| **Connection → Azure AI Search** (Entra/AAD) | Lets the agents' built-in AI Search tool query `supplychain-index`. |
| **Connection → Azure OpenAI** (Entra/AAD) | Reuses the **already-deployed `gpt-4.1` / `gpt-4.1-mini`** for other tools. The agents themselves use a small **`gpt-4.1-mini` deployment created on the Foundry account** (the Agent Service resolves models against the account, not a connected AOAI). |
| **4 agents** | Created by the **postdeploy** hook (orchestrator + 2 specialists + single baseline). |

**Auth model — still keyless to Azure.** Agent↔Search and agent↔OpenAI use the
**project's managed identity** over Entra ID. The **Function App's managed identity**
is granted **Azure AI User** on the project so it can invoke the agents
**server-side** for the UI — meaning the **browser never needs Azure credentials**.
The only inbound credential anywhere is the **Function key** (also used so the single
agent's `/ask` tool can call the API, stored in a project `CustomKeys` connection).

### The single agent's two tools

1. **Azure AI Search tool** — managed grounding over the index (hybrid + semantic),
   with citations. This is the core "chat with your messy data" experience.
2. **`/ask` OpenAPI tool** — calls the deployed REST API
   ([docs/openapi.yaml](openapi.yaml)). Ask about *model routing*, *token usage*, or
   *estimated cost* and the agent calls `/ask` and reports `model` / `routing` /
   `usage`. The agent itself runs on the **cheap** model; `/ask` demonstrates the
   internal escalation logic — a clean narrative split.

> If the Function key can't be read at deploy time, the single agent is still created
> with the **AI Search tool only**, so the demo never hard-fails. Re-run
> `python agent/setup_agent.py` later to add the `/ask` tool. (The specialists and
> orchestrator never need the key.)

---

## The demo UI (`/api/ui`)

The Function App serves a single static page (`api/static/index.html`, no build
step) with four modes:

| Mode | What it shows |
| --- | --- |
| **Chat** | Conversational Q&A against the **orchestrator**; renders the answer, **which specialists were invoked**, latency, token/cost estimate, and citations. |
| **Guided query** | A structured query builder — pick a question template + product (+ optional focus source) and run it without knowing the schema. |
| **Compare** | One question sent **twice in parallel** — single agent vs. orchestrated — with **latency and estimated cost** side by side, so the orchestration trade-off is visible. |
| **Source explorer** | Browse the raw heterogeneity: per-source-system cards (counts, source type) with **sample documents** straight from the index. |

The page loads anonymously; its API calls use the Function key. Pass the key as
`?code=<key>` in the URL (or paste it into the box at the top of the page).

### UI backend endpoints (on the Function App)

| Endpoint | Auth | Purpose |
| --- | --- | --- |
| `GET /api/ui` | anonymous | Serves the SPA. |
| `POST /api/agent/chat` | function key | `{ "question": "...", "mode": "orchestrated"\|"single" }` → answer, `agents_used`, latency, usage/cost, citations. |
| `GET /api/sources` | function key | Source-explorer catalog (facets + sample docs). |
| `POST /api/ask` | function key | Capability 2 RAG endpoint (unchanged). |

---

## Deploy

It's part of the one-command deploy:

```pwsh
azd up
```

- `deployFoundry` (Bicep param, default **true**) controls the infra.
- `DEPLOY_FOUNDRY_AGENT` (env, default **true**) controls the postdeploy agent
  creation. Set it to `false` to skip just the agents.

To (re)create or update the agents manually after a deploy:

```pwsh
azd env get-values > .env   # then load these into your shell
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri](azd env get-value SERVICE_API_ENDPOINT)).Host.Split('.')[0]
# FUNCTION_KEY lets the single agent's /ask tool be wired; omit for AI-Search-only
$env:FUNCTION_KEY = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
python -m venv .venv-agent ; .\.venv-agent\Scripts\Activate.ps1
pip install -r agent/requirements.txt
python agent/setup_agent.py
```

`setup_agent.py` is idempotent — it updates the four agents in place if they exist.

---

## Try it

### In the UI (recommended)

```pwsh
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
Start-Process "$base/api/ui?code=$key"
```

Suggested questions (each highlights a different source mix):

- `Does the emailed CoolFlow CF-72 shortage match what the ERP systems show on hand?` *(both specialists)*
- `Summarize any scanned purchase orders or packing slips that mention GreaseMax.` *(unstructured only)*
- `Compare sell-in versus sell-out for the APAC region.` *(structured only)*

Use **Compare** on any of these to see single vs. orchestrated latency + cost.

### From code (CLI)

```pwsh
python agent/chat_agent.py "Which distributor reported a shortage of CoolFlow CF-72?"
```

By default the CLI targets `FOUNDRY_AGENT_NAME` (the single agent). To chat with
the orchestrator instead, set `FOUNDRY_AGENT_NAME=supply-chain-orchestrator` in
your environment before running it.

### In the Azure AI Foundry portal

1. Open [ai.azure.com](https://ai.azure.com) → your project (`AZURE_AI_PROJECT_NAME`).
2. Go to **Agents** → pick **supply-chain-orchestrator** → **Playground**.
3. Ask a cross-source question; the run trace shows the connected specialists firing.

---

## Environment values

After `azd up`, these outputs are available via `azd env get-values`:

| Output | Meaning |
| --- | --- |
| `AZURE_AI_PROJECT_ENDPOINT` | Data-plane endpoint for the Agents SDK. |
| `AZURE_AI_FOUNDRY_ACCOUNT` / `AZURE_AI_PROJECT_NAME` | Foundry account / project names. |
| `AZURE_AI_SEARCH_CONNECTION_NAME` | Search connection the AI Search tool uses. |
| `AZURE_AI_OPENAI_CONNECTION_NAME` | Azure OpenAI connection (reused models). |
| `FOUNDRY_AGENT_NAME` | `supply-chain-assistant` (single / baseline). |
| `FOUNDRY_ORCHESTRATOR_NAME` | `supply-chain-orchestrator`. |

These are also set as app settings on the Function App so the UI backend can invoke
the agents.

---

## Troubleshooting

- **Agent creation fails with `PermissionDenied` / `connections/read`** — the
  operator running `setup_agent.py` needs the **Foundry User** role (formerly
  "Azure AI User", `53ca6127-db72-4b80-b1b0-d745d6d5456d`) at the **Foundry account**
  scope. `Azure AI Developer` alone is **not** enough — it lacks the
  `Microsoft.CognitiveServices/accounts/AIServices/connections/read` data action.
  The Bicep now grants this automatically, but a fresh assignment can take a few
  minutes to propagate on the Foundry data plane before the hook succeeds:
  ```pwsh
  $rg   = azd env get-value AZURE_RESOURCE_GROUP
  $acct = az cognitiveservices account show -g $rg -n (azd env get-value AZURE_AI_FOUNDRY_ACCOUNT) --query id -o tsv
  az role assignment create --role 53ca6127-db72-4b80-b1b0-d745d6d5456d `
    --assignee-object-id (az ad signed-in-user show --query id -o tsv) `
    --assignee-principal-type User --scope $acct
  # wait a few minutes, then re-run: python agent/setup_agent.py
  ```
- **UI says "Agent '…' not found"** — the postdeploy hook didn't run (or
  `DEPLOY_FOUNDRY_AGENT=false`). Run `python agent/setup_agent.py` to create them.
- **UI calls return 401/403** — wrong or missing Function key. Re-open with
  `?code=<key>` or paste the key into the box.
- **Agent answers without citations / can't find data** — the project managed
  identity needs a moment for RBAC to propagate (Search Index Data Reader + Search
  Service Contributor). Re-run a query after a minute, or re-run `setup_agent.py`.
- **`agents_used` is empty in Chat** — the orchestrator answered without delegating
  (common for trivial questions), or the run-step shape differs by SDK version;
  detection is best-effort and never blocks the answer.
- **`/ask` tool not present** — the Function key wasn't available at deploy time.
  Set `FUNCTION_KEY` and re-run `python agent/setup_agent.py`.
- **Model not found / `invalid_engine_error: Failed to resolve model info`** — the
  Agent Service resolves an agent's model against the **Foundry account's own**
  deployments, not the connected Azure OpenAI account. The Bicep now deploys
  `gpt-4.1-mini` on the Foundry account for this reason. If you see this after a
  manual change, deploy the model on the account and point
  `AZURE_OPENAI_CHAT_MINI_DEPLOYMENT` at that deployment name:
  ```pwsh
  $rg = azd env get-value AZURE_RESOURCE_GROUP
  az cognitiveservices account deployment create -g $rg -n (azd env get-value AZURE_AI_FOUNDRY_ACCOUNT) `
    --deployment-name gpt-4.1-mini --model-name gpt-4.1-mini --model-version 2025-04-14 `
    --model-format OpenAI --sku-name Standard --sku-capacity 20
  ```
