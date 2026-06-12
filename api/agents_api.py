"""
agents_api.py  -  Server-side runner for the Foundry agents (used by the UI).

The Function App invokes the Foundry agents with its OWN Managed Identity (granted
"Azure AI User" on the project), so the browser never needs Azure credentials. It
can run either:
  - the single all-source assistant (baseline), or
  - the orchestrator, which fans out to the unstructured + structured specialists.

For each run it returns the answer, any citations, which specialist sub-agents the
orchestrator actually invoked, wall-clock latency, and a best-effort token/cost
estimate (reused from router.py) so the UI's side-by-side compare is meaningful.

Keyless: DefaultAzureCredential -> Managed Identity. No keys are read.
"""
from __future__ import annotations

import os
import time

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient

import router

# Connected-agent tool names (must match agent/setup_agent.py).
_UNSTRUCTURED_TOOL = "unstructured_sources"
_STRUCTURED_TOOL = "structured_sources"
_TOOL_LABELS = {
    _UNSTRUCTURED_TOOL: "Unstructured-source agent (emails / PDFs)",
    _STRUCTURED_TOOL: "Structured-source agent (ERP CSVs)",
}

MODE_SINGLE = "single"
MODE_ORCHESTRATED = "orchestrated"


class AgentRunner:
    def __init__(self, credential: TokenCredential | None = None):
        self.cred = credential or DefaultAzureCredential()
        endpoint = _require("AZURE_AI_PROJECT_ENDPOINT")
        self.project = AIProjectClient(endpoint=endpoint, credential=self.cred)
        self.agents = self.project.agents
        self.single_name = os.environ.get("FOUNDRY_AGENT_NAME", "supply-chain-assistant")
        self.orchestrator_name = os.environ.get("FOUNDRY_ORCHESTRATOR_NAME", "supply-chain-orchestrator")
        self.mini_family = router._family_of(
            os.environ.get("AZURE_OPENAI_CHAT_MINI_DEPLOYMENT", "gpt-4.1-mini"), "gpt-4.1-mini"
        )
        self._ids: dict[str, str] = {}

    def _agent_id(self, name: str) -> str:
        if name not in self._ids:
            agent = next((a for a in self.agents.list_agents() if a.name == name), None)
            if agent is None:
                raise RuntimeError(
                    f"Agent '{name}' not found in the project. Run agent/setup_agent.py."
                )
            self._ids[name] = agent.id
        return self._ids[name]

    def run(self, question: str, mode: str = MODE_ORCHESTRATED) -> dict:
        name = self.orchestrator_name if mode == MODE_ORCHESTRATED else self.single_name
        agent_id = self._agent_id(name)

        t0 = time.perf_counter()
        thread = self.agents.threads.create()
        self.agents.messages.create(thread_id=thread.id, role="user", content=question)
        run = self.agents.runs.create_and_process(thread_id=thread.id, agent_id=agent_id)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        status = getattr(run, "status", "")
        if status == "failed":
            return {
                "mode": mode, "agent": name, "status": "failed",
                "error": str(getattr(run, "last_error", "unknown error")),
                "latency_ms": latency_ms,
            }

        answer, citations = self._latest_answer(thread.id)
        agents_used = self._agents_used(thread.id, run.id) if mode == MODE_ORCHESTRATED else []

        prompt_tokens, completion_tokens = self._usage(run)
        cost = router.estimate_cost(self.mini_family, prompt_tokens, completion_tokens)

        return {
            "mode": mode,
            "agent": name,
            "status": status or "completed",
            "answer": answer,
            "citations": citations,
            "agents_used": agents_used,
            "latency_ms": latency_ms,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "estimated_cost_usd": round(cost, 6),
            },
        }

    # -- helpers ----------------------------------------------------------
    def _latest_answer(self, thread_id: str) -> tuple[str, list[dict]]:
        messages = list(self.agents.messages.list(thread_id=thread_id))
        assistant = next((m for m in messages if getattr(m, "role", "") == "assistant"), None)
        if assistant is None:
            return "(no response)", []

        parts: list[str] = []
        for tm in getattr(assistant, "text_messages", []) or []:
            value = getattr(getattr(tm, "text", None), "value", None)
            if value:
                parts.append(value)
        text = "\n".join(parts) if parts else "(empty response)"

        citations: list[dict] = []
        for ann in getattr(assistant, "url_citation_annotations", []) or []:
            uc = getattr(ann, "url_citation", None)
            citations.append({
                "title": getattr(uc, "title", None) or getattr(ann, "text", "source"),
                "url": getattr(uc, "url", "") or "",
            })
        return text, citations

    def _agents_used(self, thread_id: str, run_id: str) -> list[str]:
        """Detect which connected specialists were invoked, robust to SDK shape."""
        used: set[str] = set()
        try:
            steps = self.agents.run_steps.list(thread_id=thread_id, run_id=run_id)
            for step in steps:
                blob = ""
                try:
                    blob = str(step.as_dict())
                except Exception:  # noqa: BLE001
                    blob = str(step)
                if _UNSTRUCTURED_TOOL in blob:
                    used.add(_UNSTRUCTURED_TOOL)
                if _STRUCTURED_TOOL in blob:
                    used.add(_STRUCTURED_TOOL)
        except Exception:  # noqa: BLE001 - never fail the request over telemetry
            pass
        return [_TOOL_LABELS[t] for t in (_UNSTRUCTURED_TOOL, _STRUCTURED_TOOL) if t in used]

    @staticmethod
    def _usage(run) -> tuple[int, int]:
        usage = getattr(run, "usage", None)
        if not usage:
            return 0, 0
        return int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0)


def _require(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val
