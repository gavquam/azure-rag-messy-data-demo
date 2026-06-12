"""
chat_agent.py  -  Interactive REPL to talk to the Foundry "Supply Chain Assistant".

Demonstrates the managed-agent consumption pattern: Microsoft-managed threads,
server-side tool orchestration (Azure AI Search + /ask), and auditable citations.
Keyless to Azure via DefaultAzureCredential.

    python agent/chat_agent.py            # uses AZURE_AI_PROJECT_ENDPOINT from env
    python agent/chat_agent.py "Which distributor reported a CoolFlow shortage?"
"""

from __future__ import annotations

import os
import sys

from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _print_latest_answer(agents, thread_id: str) -> None:
    """Print the most recent assistant message plus any citations."""
    messages = list(agents.messages.list(thread_id=thread_id))
    assistant = next((m for m in messages if getattr(m, "role", "") == "assistant"), None)
    if assistant is None:
        print("(no response)")
        return

    # Message text (GA messages expose text content via text_messages).
    text_parts = []
    for tm in getattr(assistant, "text_messages", []) or []:
        value = getattr(getattr(tm, "text", None), "value", None)
        if value:
            text_parts.append(value)
    print("\nAssistant:\n" + ("\n".join(text_parts) if text_parts else "(empty)"))

    # Citations / annotations (best-effort across SDK shapes).
    citations = list(getattr(assistant, "url_citation_annotations", []) or [])
    if citations:
        print("\nCitations:")
        for i, c in enumerate(citations, 1):
            uc = getattr(c, "url_citation", None)
            title = getattr(uc, "title", None) or getattr(c, "text", "source")
            url = getattr(uc, "url", "")
            print(f"  [{i}] {title} {url}".rstrip())


def _ask(agents, agent_id: str, thread_id: str, question: str) -> None:
    agents.messages.create(thread_id=thread_id, role="user", content=question)
    run = agents.runs.create_and_process(thread_id=thread_id, agent_id=agent_id)
    if getattr(run, "status", "") == "failed":
        print(f"Run failed: {getattr(run, 'last_error', 'unknown error')}", file=sys.stderr)
        return
    _print_latest_answer(agents, thread_id)


def main() -> int:
    project_endpoint = _env("AZURE_AI_PROJECT_ENDPOINT")
    if not project_endpoint:
        print("ERROR: AZURE_AI_PROJECT_ENDPOINT is not set (run `azd env get-values`).", file=sys.stderr)
        return 2
    agent_name = _env("FOUNDRY_AGENT_NAME", "supply-chain-assistant")

    project_client = AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential())
    agents = project_client.agents

    agent = next((a for a in agents.list_agents() if a.name == agent_name), None)
    if agent is None:
        print(f"ERROR: agent '{agent_name}' not found. Run: python agent/setup_agent.py", file=sys.stderr)
        return 1

    thread = agents.threads.create()
    print(f"Connected to '{agent.name}'. Type a question (or 'exit').")

    one_shot = " ".join(sys.argv[1:]).strip()
    if one_shot:
        _ask(agents, agent.id, thread.id, one_shot)
        return 0

    while True:
        try:
            question = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not question or question.lower() in {"exit", "quit"}:
            break
        _ask(agents, agent.id, thread.id, question)
    return 0


if __name__ == "__main__":
    sys.exit(main())
