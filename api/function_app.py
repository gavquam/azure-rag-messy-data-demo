"""
function_app.py  -  REST API host + demo UI.

Capability 2 (API-first RAG):
  GET  /api/health        -> liveness probe
  POST /api/ask           -> { "question": "...", "top_k": 6 } -> grounded, cited answer

Capability 1 (Foundry agents) + UI backend:
  GET  /api/ui            -> the single-page demo UI (chat / guided / compare / sources)
  GET  /api/sources       -> source-explorer catalog (facets + sample docs)
  POST /api/agent/chat    -> { "question": "...", "mode": "orchestrated"|"single" }

The same RagEngine powers query_cli.py; the agent endpoints invoke the Foundry
agents server-side with the Function's Managed Identity (granted "Azure AI User"
on the project), so the browser never needs Azure credentials. Auth to Azure is
keyless throughout; the only inbound credential is the Functions key.
"""
import json
import logging
import os

import azure.functions as func

from rag import RagEngine

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# Lazily-built singletons (reuse credential + clients per worker).
_engine: "RagEngine | None" = None
_runner = None
_catalog = None
_UI_HTML: "str | None" = None


def _get_engine() -> RagEngine:
    global _engine
    if _engine is None:
        _engine = RagEngine()
    return _engine


def _get_runner():
    global _runner
    if _runner is None:
        from agents_api import AgentRunner
        _runner = AgentRunner()
    return _runner


def _get_catalog():
    global _catalog
    if _catalog is None:
        from catalog import Catalog
        _catalog = Catalog()
    return _catalog


@app.route(route="health", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def health(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps({"status": "ok"}), mimetype="application/json", status_code=200
    )


@app.route(route="ask", methods=["POST"])
def ask(req: func.HttpRequest) -> func.HttpResponse:
    try:
        body = req.get_json()
    except ValueError:
        return _err("Request body must be JSON with a 'question' field.", 400)

    question = (body or {}).get("question", "").strip()
    if not question:
        return _err("Missing 'question'.", 400)
    top_k = int((body or {}).get("top_k", 6))

    try:
        answer = _get_engine().ask(question, top_k=top_k)
    except Exception as exc:  # surface a clean error; details go to App Insights
        logging.exception("ask failed")
        return _err(f"Internal error: {exc}", 500)

    return func.HttpResponse(
        json.dumps(answer.to_dict()), mimetype="application/json", status_code=200
    )


@app.route(route="agent/chat", methods=["POST"])
def agent_chat(req: func.HttpRequest) -> func.HttpResponse:
    """Run a question through the single agent or the orchestrated multi-agent."""
    try:
        body = req.get_json()
    except ValueError:
        return _err("Request body must be JSON with a 'question' field.", 400)

    question = (body or {}).get("question", "").strip()
    if not question:
        return _err("Missing 'question'.", 400)
    mode = (body or {}).get("mode", "orchestrated").strip().lower()
    if mode not in ("orchestrated", "single"):
        return _err("'mode' must be 'orchestrated' or 'single'.", 400)

    try:
        result = _get_runner().run(question, mode=mode)
    except Exception as exc:
        logging.exception("agent chat failed")
        return _err(f"Agent error: {exc}", 500)

    return func.HttpResponse(
        json.dumps(result), mimetype="application/json", status_code=200
    )


@app.route(route="sources", methods=["GET"])
def sources(req: func.HttpRequest) -> func.HttpResponse:
    """Source-explorer catalog: counts by source + sample documents."""
    try:
        data = _get_catalog().overview()
    except Exception as exc:
        logging.exception("sources failed")
        return _err(f"Catalog error: {exc}", 500)
    return func.HttpResponse(
        json.dumps(data), mimetype="application/json", status_code=200
    )


@app.route(route="ui", methods=["GET"], auth_level=func.AuthLevel.ANONYMOUS)
def ui(req: func.HttpRequest) -> func.HttpResponse:
    """Serve the single-page demo UI. The page itself loads anonymously; its API
    calls require the Functions key (read from ?code= or pasted in the page)."""
    global _UI_HTML
    if _UI_HTML is None:
        path = os.path.join(os.path.dirname(__file__), "static", "index.html")
        with open(path, "r", encoding="utf-8") as fh:
            _UI_HTML = fh.read()
    return func.HttpResponse(_UI_HTML, mimetype="text/html", status_code=200)


def _err(message: str, status: int) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps({"error": message}), mimetype="application/json", status_code=status
    )

