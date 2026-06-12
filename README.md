# Messy Data, Many Sources — Azure AI Search + Foundry / Copilot Studio + API-first RAG

A fully reproducible, **single-command** Azure proof-of-concept that grounds an AI
assistant on **messy, heterogeneous supply-chain data** — unstructured emails and
scanned PDFs *plus* structured ERP exports from JD Edwards, Oracle, and SAP — into
**one shared Azure AI Search index**.

It ships **two consumption patterns** over the same index:

1. **Conversational / low-code agent** grounded on the index — choose either:
   - **Azure AI Foundry agents** (Azure-native, **no Copilot Studio license
     needed**) — an **orchestrator that routes to two specialist sub-agents**
     (unstructured emails/PDFs vs. structured ERP rows), plus a **single-page demo
     UI** with chat, a guided query builder, a single-vs-orchestrated compare view,
     and a source explorer — see [docs/FOUNDRY.md](docs/FOUNDRY.md); or
   - **Copilot Studio agent** (low-code) — see [docs/COPILOT_STUDIO.md](docs/COPILOT_STUDIO.md).
2. **API-first / "under the hood"** — a standalone Python CLI and a REST API
   (Azure Functions) that call Azure OpenAI + Azure AI Search **directly**, return
   **auditable citations**, and demonstrate **cost-conscious model routing**.

> ⚠️ **All data is clearly synthetic.** It is generated locally by
> [data/generate_data.py](data/generate_data.py) and every record carries a
> `SYNTHETIC SAMPLE DATA` banner. No real customer data is used or invented.

> 📘 **New here? Start with the [guided walkthrough](docs/DEMO_WALKTHROUGH.md)** — a
> numbered, hands-on tour of the whole environment. The full doc map is in
> [Documentation](#documentation) below.

---

## What makes the data "messy" (and why that's the point)

| Source | Format | Mess |
| --- | --- | --- |
| Supplier emails | `.eml` / `.txt` | Free text, inconsistent product names, typos |
| Scanned POs / packing slips | Image-only PDF | No text layer → needs OCR (Document Intelligence) |
| JD Edwards inventory | CSV | Julian dates, cryptic item codes |
| Oracle EBS sell-in / Fusion sell-out | CSV | Different column names, gallons vs liters |
| SAP ECC orders / S4 inventory | CSV | Yet another schema, drums/lbs units |
| APAC spreadsheet export | CSV | Mixed units, distributor aliases |

Everything is normalized to a **canonical record** (product, SKU, region, country,
distributor, quantity in **liters/kg**, transaction type) and indexed with
`source_system`, `file_name`, `row_id`, and `timestamp` for full **auditability**.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full diagram and data flow.

- **Unstructured** (emails, PDFs) → native AI Search **indexers + skillsets** with
  **integrated vectorization** (Document Intelligence layout for scanned PDFs).
- **Structured** (ERP CSVs) → normalized in Python, embedded, and **pushed** into
  the same index.
- **Retrieval** → **hybrid** (keyword + vector) + **semantic ranker**.
- **Auth** → **100% keyless**: Managed Identity + Entra RBAC everywhere. No keys or
  connection strings in code or config.

---

## Prerequisites

- [Azure Developer CLI (`azd`)](https://aka.ms/azd)
- [Azure CLI (`az`)](https://learn.microsoft.com/cli/azure/install-azure-cli)
- Python 3.11+
- An Azure subscription with quota for Azure OpenAI in your target region
  (default: `eastus2`) and permission to create resource groups + role assignments.

---

## Deploy to your own sandbox (one command)

Clone the repo, sign in, and deploy. Everything — infrastructure, synthetic data,
ingestion, the REST API, and the Foundry agents — comes up with a single command in
**your own subscription**:

```pwsh
git clone https://github.com/gavquam/azure-rag-messy-data-demo.git
cd azure-rag-messy-data-demo

azd auth login
azd up
```

You'll be prompted for an environment name, an Azure subscription, and a region.

`azd up` will:

1. Provision all resources (subscription-scope Bicep → one resource group).
2. Run the **postprovision** hook ([scripts/ingest.ps1](scripts/ingest.ps1) /
   [scripts/ingest.sh](scripts/ingest.sh)) which generates the synthetic data and
   runs the **end-to-end ingestion** ([ingestion/run_ingestion.py](ingestion/run_ingestion.py)).
3. Deploy the REST API (Azure Functions, `api` service).
4. Run the **postdeploy** hook ([scripts/setup-foundry-agent.ps1](scripts/setup-foundry-agent.ps1) /
   [scripts/setup-foundry-agent.sh](scripts/setup-foundry-agent.sh)) which creates the
   **Foundry agents** — orchestrator + two specialists + a single baseline agent
   ([agent/setup_agent.py](agent/setup_agent.py)).

When it finishes, `azd` prints the API endpoint (`SERVICE_API_ENDPOINT`) and the
search/OpenAI endpoints.

---

## Try it — API-first (Capability 2)

Export the environment values, then run the CLI:

```pwsh
azd env get-values > .env
cd api
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python query_cli.py "Which distributor reported a shortage of CoolFlow CF-72?"
```

Sample questions that exercise the messy data:

- `Which distributor reported a shortage of CoolFlow CF-72?` *(unstructured email)*
- `How much HydraLube HD-150 is on hand across all systems?` *(structured, multi-ERP)*
- `Summarize the purchase order in the scanned packing slip for GreaseMax.` *(OCR PDF)*
- `Compare sell-in versus sell-out for the APAC region.` *(escalates to gpt-4.1)*
- `What units were originally reported for the SAP S4 inventory of ThermShield?` *(normalization audit)*

Each answer includes **numbered citations** (source system, file, row, timestamp),
the **model** that was selected, **token usage**, and an **estimated cost**.

### Call the REST API directly

```pwsh
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
curl -X POST "$base/api/ask" `
  -H "x-functions-key: $key" -H "Content-Type: application/json" `
  -d '{"question":"How much HydraLube HD-150 is on hand across all systems?"}'
```

---

## Try it — conversational agent (Capability 1)

**Azure-native (no Copilot Studio license):** `azd up` creates an **orchestrator +
two specialist agents** and a **single-page UI** served by the Function App.

Open the UI (it has chat, a guided query builder, a single-vs-orchestrated compare
view, and a source explorer):

```pwsh
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
Start-Process "$base/api/ui?code=$key"
```

Or chat from code (defaults to the single agent; set
`FOUNDRY_AGENT_NAME=supply-chain-orchestrator` to target the orchestrator):

```pwsh
python agent/chat_agent.py "Which distributor reported a shortage of CoolFlow CF-72?"
```

See [docs/FOUNDRY.md](docs/FOUNDRY.md) for the agent topology, the UI modes, and how
the single agent also surfaces the cost-routing story via its `/ask` tool.

**Copilot Studio (low-code):** follow [docs/COPILOT_STUDIO.md](docs/COPILOT_STUDIO.md).
It covers **both** wiring options: the native **Azure AI Search knowledge source**
and a **custom connector** built from [docs/openapi.yaml](docs/openapi.yaml).

---

## Cost

This PoC is built for low cost (Basic Search, Flex Consumption Functions,
gpt-4.1-mini default with selective escalation). See [docs/COST.md](docs/COST.md)
for the breakdown and the model-routing strategy.

---

## Tear down

```pwsh
azd down --purge
```

`--purge` also purges soft-deleted Azure OpenAI / Document Intelligence accounts so
the environment is fully reclaimed.

---

## Documentation

| Doc | Read it when you want to… |
| --- | --- |
| **[docs/DEMO_WALKTHROUGH.md](docs/DEMO_WALKTHROUGH.md)** | **Start here.** A numbered, hands-on guided tour of the whole environment — data, infra, ingestion, the API, model routing, and both consumption patterns — with the design *why / trade-offs* at each step. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Understand the end-to-end data flow, the shared index schema, and the security posture (diagram included). |
| [docs/FOUNDRY.md](docs/FOUNDRY.md) | Use Capability 1 the Azure-native way — the Foundry orchestrator + specialist agents and the single-page demo UI. |
| [docs/COPILOT_STUDIO.md](docs/COPILOT_STUDIO.md) | Use Capability 1 the low-code way — wire a Copilot Studio agent to the index (native knowledge or custom connector). |
| [docs/COST.md](docs/COST.md) | See the cost breakdown and the model-routing strategy. |
| [docs/openapi.yaml](docs/openapi.yaml) | Import the REST contract for custom connectors or client generation. |

A typical first run: deploy with `azd up`, then follow
[docs/DEMO_WALKTHROUGH.md](docs/DEMO_WALKTHROUGH.md) end to end.

## Repository layout

```
infra/            Bicep IaC (subscription scope → one resource group)
data/             Synthetic data generator (emails, scanned PDFs, ERP CSVs)
ingestion/        Index/skillset/indexer defs + normalization + orchestrator
api/              REST API + demo UI (Azure Functions) + CLI + model router
                  (Capability 2 + the Capability 1 UI backend; static UI in api/static)
agent/            Foundry agents: orchestrator + specialists setup + chat CLI (Capability 1)
scripts/          azd hooks: postprovision ingestion + postdeploy agent setup
docs/             Architecture, Foundry + Copilot Studio guides, cost, OpenAPI spec
```
