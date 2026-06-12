"""
setup_agent.py  -  Create/update the Foundry supply-chain agents.

This is the managed-agent consumption pattern (Capability 1) - the Azure-native
replacement for the Copilot Studio low-code agent when no Copilot Studio license
is available. It creates FOUR agents, all grounded on the SAME `supplychain-index`:

  1. supply-chain-assistant     - single all-source agent (baseline for the UI's
                                   side-by-side compare). Tools: AI Search over the
                                   whole index + best-effort /ask OpenAPI tool.
  2. unstructured-source-agent  - specialist scoped to emails + scanned PDFs.
  3. structured-source-agent    - specialist scoped to normalized ERP CSV rows.
  4. supply-chain-orchestrator  - calls (2) and (3) as connected-agent tools and
                                   synthesizes one cited answer.

Auth model (keyless except the inbound Function key):
  - The agent <-> Search and agent <-> Azure OpenAI links use the project's
    managed identity over Entra ID (connections created in foundry.bicep).
  - The single agent's /ask tool needs the Function key (an inbound API credential).
    It is read from the FUNCTION_KEY env var (set by the postdeploy hook via `az
    functionapp keys list`) and stored in a project "CustomKeys" connection. If that
    step fails, the single agent is still created with the AI Search tool so the demo
    never hard-fails. The specialists and orchestrator never need the key.

Run via the postdeploy hook (scripts/setup-foundry-agent.*) or manually:
    python agent/setup_agent.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from azure.ai.agents.models import (
    AzureAISearchTool,
    AzureAISearchQueryType,
    ConnectedAgentTool,
    OpenApiTool,
    OpenApiConnectionAuthDetails,
    OpenApiConnectionSecurityScheme,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
OPENAPI_PATH = REPO_ROOT / "docs" / "openapi.yaml"

# --- OData filters that split the shared index by data "shape" ---------------
# (source_type values are set during ingestion - see ingestion/run_ingestion.py
#  and ingestion/normalize.py.)
UNSTRUCTURED_FILTER = "source_type eq 'email' or source_type eq 'scanned_doc'"
STRUCTURED_FILTER = "source_type eq 'erp_csv'"

# --- Connected-agent tool names (must match ^[a-zA-Z0-9_-]+$) ----------------
UNSTRUCTURED_TOOL = "unstructured_sources"
STRUCTURED_TOOL = "structured_sources"

# --- Agent names -------------------------------------------------------------
UNSTRUCTURED_AGENT = "unstructured-source-agent"
STRUCTURED_AGENT = "structured-source-agent"

AGENT_INSTRUCTIONS = (
    "You are the Supply Chain Assistant, an analyst for a company whose data is "
    "scattered across ERP exports, supplier emails, scanned PDFs, and spreadsheets. "
    "All of that messy data has been unified into a single Azure AI Search index.\n\n"
    "How to answer:\n"
    "- ALWAYS ground answers in the Azure AI Search tool. Search the index, then "
    "answer ONLY from what you retrieve. If the index has nothing relevant, say so.\n"
    "- ALWAYS cite your sources (file name / source system / row id) so a human can "
    "audit the answer. Never invent citations.\n"
    "- The data is clearly synthetic; treat it as real for the purpose of the demo.\n"
    "- When the user asks about model routing, token usage, or the estimated cost of "
    "answering, call the `ask` operation of the Supply Chain RAG API tool and report "
    "the `model`, `routing`, and `usage` fields it returns.\n"
    "- Be concise and decision-oriented: lead with the answer, then the evidence."
)

UNSTRUCTURED_INSTRUCTIONS = (
    "You are the Unstructured-Source Specialist. You ONLY know about free-text, "
    "human-authored supply-chain sources: supplier emails and scanned PDF documents "
    "(purchase orders, packing slips, faxes) that were OCR'd. Use the Azure AI Search "
    "tool (already scoped to those sources) to find evidence, then answer ONLY from "
    "what you retrieve and ALWAYS cite the file name / source system / row id. If the "
    "unstructured sources don't cover it, say so plainly - do not guess."
)

STRUCTURED_INSTRUCTIONS = (
    "You are the Structured-Source Specialist. You ONLY know about structured ERP "
    "exports normalized from JD Edwards, Oracle, SAP, and the APAC spreadsheet (CSV "
    "rows: products, SKUs, quantities normalized to liters/kg, regions, distributors, "
    "transaction types). Use the Azure AI Search tool (already scoped to those sources) "
    "to find evidence, then answer ONLY from what you retrieve and ALWAYS cite the "
    "source system / file / row id. If the structured sources don't cover it, say so."
)

ORCHESTRATOR_INSTRUCTIONS = (
    "You are the Supply Chain Orchestrator. The company's messy data lives in two very "
    "different shapes, each owned by a specialist sub-agent you can call as a tool:\n"
    f"- '{UNSTRUCTURED_TOOL}': supplier emails + scanned PDFs (free text / OCR).\n"
    f"- '{STRUCTURED_TOOL}': normalized ERP CSV rows (JD Edwards, Oracle, SAP, APAC).\n\n"
    "Your job:\n"
    "1. Decide which specialist(s) the question needs. Questions about emails, faxes, "
    "POs, packing slips or supplier complaints -> unstructured. Questions about "
    "quantities, inventory, sell-in/sell-out, totals across systems -> structured. "
    "Cross-cutting questions (e.g. 'does the emailed shortage match what the ERP "
    "shows?') -> call BOTH and reconcile.\n"
    "2. Call the specialist(s), then synthesize ONE coherent answer.\n"
    "3. Preserve every citation the specialists return (file / system / row id). Never "
    "invent facts or citations; if the specialists can't answer, say so.\n"
    "4. When you combine both sources, briefly note where they agree or conflict - that "
    "reconciliation across messy systems is the whole point."
)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _require(name: str) -> str:
    val = _env(name)
    if not val:
        print(f"ERROR: required environment variable {name} is not set.", file=sys.stderr)
        sys.exit(2)
    return val


def _normalize_api_base(hostname: str) -> str:
    """SERVICE_API_ENDPOINT may be a bare host or a full URL. Return https://host/api."""
    host = hostname.strip().rstrip("/")
    if host.startswith("http://") or host.startswith("https://"):
        base = host
    else:
        base = f"https://{host}"
    return base if base.endswith("/api") else f"{base}/api"


def _load_openapi_spec(api_base_url: str) -> dict:
    """Load docs/openapi.yaml and point its server at the live Function host."""
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    spec["servers"] = [{"url": api_base_url, "description": "Deployed Azure Functions host"}]
    return spec


def _create_function_key_connection(credential: DefaultAzureCredential) -> str | None:
    """
    Create/update a CustomKeys project connection holding the Function key, so the
    /ask OpenAPI tool can authenticate. Returns the connection name on success,
    or None if prerequisites are missing or the call fails (graceful fallback).
    """
    function_key = _env("FUNCTION_KEY")
    subscription_id = _env("AZURE_SUBSCRIPTION_ID")
    resource_group = _env("AZURE_RESOURCE_GROUP")
    account = _env("AZURE_AI_FOUNDRY_ACCOUNT")
    project = _env("AZURE_AI_PROJECT_NAME")
    api_base = _normalize_api_base(_require("SERVICE_API_ENDPOINT"))

    missing = [
        n
        for n, v in {
            "FUNCTION_KEY": function_key,
            "AZURE_SUBSCRIPTION_ID": subscription_id,
            "AZURE_RESOURCE_GROUP": resource_group,
            "AZURE_AI_FOUNDRY_ACCOUNT": account,
            "AZURE_AI_PROJECT_NAME": project,
        }.items()
        if not v
    ]
    if missing:
        print(
            "WARNING: skipping /ask tool wiring - missing env: " + ", ".join(missing),
            file=sys.stderr,
        )
        return None

    conn_name = "supply-chain-api-conn"
    url = (
        f"https://management.azure.com/subscriptions/{subscription_id}"
        f"/resourceGroups/{resource_group}/providers/Microsoft.CognitiveServices"
        f"/accounts/{account}/projects/{project}/connections/{conn_name}"
        f"?api-version=2025-04-01-preview"
    )
    body = {
        "properties": {
            "category": "CustomKeys",
            "target": api_base,
            "authType": "CustomKeys",
            "isSharedToAll": True,
            "credentials": {"keys": {"x-functions-key": function_key}},
            "metadata": {},
        }
    }
    token = credential.get_token("https://management.azure.com/.default").token
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="PUT",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status in (200, 201):
                print(f"  - /ask tool connection '{conn_name}' ready.")
                return conn_name
            print(f"WARNING: connection PUT returned HTTP {resp.status}.", file=sys.stderr)
            return None
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:500]
        print(f"WARNING: could not create /ask connection (HTTP {err.code}): {detail}", file=sys.stderr)
        return None
    except Exception as err:  # noqa: BLE001 - best-effort, never break the demo
        print(f"WARNING: could not create /ask connection: {err}", file=sys.stderr)
        return None


def _build_search_tool(search_conn_id: str, index_name: str, odata_filter: str | None):
    """Build an Azure AI Search grounding tool, optionally scoped by an OData filter."""
    kwargs = dict(
        index_connection_id=search_conn_id,
        index_name=index_name,
        query_type=AzureAISearchQueryType.VECTOR_SEMANTIC_HYBRID,
        top_k=6,
    )
    if odata_filter:
        kwargs["filter"] = odata_filter
    tool = AzureAISearchTool(**kwargs)
    return tool


def _upsert_agent(agents, name: str, *, model: str, instructions: str,
                  tools: list, tool_resources=None):
    """Create the agent, or update it in place if one with this name already exists."""
    existing = next((a for a in agents.list_agents() if a.name == name), None)
    if existing:
        agent = agents.update_agent(
            existing.id, model=model, name=name, instructions=instructions,
            tools=tools, tool_resources=tool_resources,
        )
        print(f"  - updated agent '{name}' (id: {agent.id})")
    else:
        agent = agents.create_agent(
            model=model, name=name, instructions=instructions,
            tools=tools, tool_resources=tool_resources,
        )
        print(f"  - created agent '{name}' (id: {agent.id})")
    return agent


def main() -> int:
    project_endpoint = _require("AZURE_AI_PROJECT_ENDPOINT")
    search_conn_name = _require("AZURE_AI_SEARCH_CONNECTION_NAME")
    index_name = _env("AZURE_SEARCH_INDEX_NAME", "supplychain-index")
    model = _require("AZURE_OPENAI_CHAT_MINI_DEPLOYMENT")  # cheap model for the agents
    single_agent_name = _env("FOUNDRY_AGENT_NAME", "supply-chain-assistant")
    orchestrator_name = _env("FOUNDRY_ORCHESTRATOR_NAME", "supply-chain-orchestrator")

    credential = DefaultAzureCredential()
    project_client = AIProjectClient(endpoint=project_endpoint, credential=credential)
    agents = project_client.agents
    search_conn = project_client.connections.get(name=search_conn_name)

    print(f"==> Configuring Foundry agents on {project_endpoint}")

    # ---------------------------------------------------------------------
    # 1) Single all-source assistant (baseline for the side-by-side compare).
    #    Tools: AI Search (all sources) + best-effort /ask OpenAPI (cost detail).
    # ---------------------------------------------------------------------
    single_search = _build_search_tool(search_conn.id, index_name, odata_filter=None)
    single_tools = list(single_search.definitions)
    single_resources = single_search.resources
    print(f"  - AI Search tool (all sources) -> index '{index_name}'")

    api_conn_name = _create_function_key_connection(credential)
    if api_conn_name:
        api_conn = project_client.connections.get(name=api_conn_name)
        spec = _load_openapi_spec(_normalize_api_base(_env("SERVICE_API_ENDPOINT")))
        openapi_tool = OpenApiTool(
            name="supply_chain_api",
            spec=spec,
            description="Grounded RAG over the supply-chain index with model routing and per-call cost.",
            auth=OpenApiConnectionAuthDetails(
                security_scheme=OpenApiConnectionSecurityScheme(connection_id=api_conn.id)
            ),
        )
        single_tools += list(openapi_tool.definitions)
        print("  - /ask OpenAPI tool enabled (cost + routing detail)")
    else:
        print("  - /ask OpenAPI tool SKIPPED; single agent uses AI Search only")

    _upsert_agent(
        agents, single_agent_name, model=model, instructions=AGENT_INSTRUCTIONS,
        tools=single_tools, tool_resources=single_resources,
    )

    # ---------------------------------------------------------------------
    # 2) Two specialist sub-agents, each scoped to one data "shape".
    # ---------------------------------------------------------------------
    unstructured_tool = _build_search_tool(search_conn.id, index_name, UNSTRUCTURED_FILTER)
    unstructured_agent = _upsert_agent(
        agents, UNSTRUCTURED_AGENT, model=model, instructions=UNSTRUCTURED_INSTRUCTIONS,
        tools=list(unstructured_tool.definitions), tool_resources=unstructured_tool.resources,
    )
    structured_tool = _build_search_tool(search_conn.id, index_name, STRUCTURED_FILTER)
    structured_agent = _upsert_agent(
        agents, STRUCTURED_AGENT, model=model, instructions=STRUCTURED_INSTRUCTIONS,
        tools=list(structured_tool.definitions), tool_resources=structured_tool.resources,
    )

    # ---------------------------------------------------------------------
    # 3) Orchestrator: calls the two specialists as connected-agent tools.
    # ---------------------------------------------------------------------
    connected = [
        ConnectedAgentTool(
            id=unstructured_agent.id, name=UNSTRUCTURED_TOOL,
            description="Answers from supplier EMAILS and scanned PDF documents (free text / OCR).",
        ),
        ConnectedAgentTool(
            id=structured_agent.id, name=STRUCTURED_TOOL,
            description="Answers from normalized ERP CSV rows (JD Edwards, Oracle, SAP, APAC).",
        ),
    ]
    orchestrator_tools: list = []
    for c in connected:
        orchestrator_tools += list(c.definitions)
    _upsert_agent(
        agents, orchestrator_name, model=model, instructions=ORCHESTRATOR_INSTRUCTIONS,
        tools=orchestrator_tools, tool_resources=None,
    )

    print("==> Done. Agents ready:")
    print(f"    single        : {single_agent_name}")
    print(f"    specialists   : {UNSTRUCTURED_AGENT}, {STRUCTURED_AGENT}")
    print(f"    orchestrator  : {orchestrator_name}")
    print("    Try the UI (served by the Function App) or: python agent/chat_agent.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
