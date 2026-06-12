"""
query_cli.py  -  Standalone CLI for the API-first RAG example (no Copilot UI).

Demonstrates calling Azure OpenAI + Azure AI Search directly to answer a supply-
chain question with auditable citations, model routing, and per-call cost.

Usage (after `azd up`, with env vars from azd or a .env loaded):
    python query_cli.py "Which distributor reported a shortage of CoolFlow CF-72?"
    python query_cli.py --json "How much HydraLube HD-150 is on hand across all systems?"

Run `azd env get-values > .env` first, or set the AZURE_* variables yourself.
Auth is keyless - it uses your `az login` identity (DefaultAzureCredential).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from rag import RagEngine


def _load_dotenv_if_present() -> None:
    """Minimal .env loader so the CLI works after `azd env get-values > .env`."""
    for path in (".env", os.path.join("..", ".env")):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    os.environ.setdefault(key.strip(), val.strip().strip('"'))
            break


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the supply-chain index a question.")
    parser.add_argument("question", help="Natural-language question.")
    parser.add_argument("--top-k", type=int, default=6, help="Number of sources to retrieve.")
    parser.add_argument("--json", action="store_true", help="Emit raw JSON.")
    args = parser.parse_args()

    _load_dotenv_if_present()
    try:
        answer = RagEngine().ask(args.question, top_k=args.top_k)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(answer.to_dict(), indent=2))
        return 0

    print("\n" + "=" * 78)
    print(f"Q: {answer.question}")
    print("=" * 78)
    print(answer.answer)
    print("\n--- Citations (auditable) ---")
    for c in answer.citations:
        print(f"  [{c.ref}] {c.source_system} | {c.file_name} | row {c.row_id or 'n/a'} "
              f"| {c.timestamp or 'n/a'}")
    print("\n--- Routing & cost ---")
    print(f"  model: {answer.model} ({answer.route_tier}) - {answer.route_reason}")
    print(f"  tokens: prompt={answer.prompt_tokens}, completion={answer.completion_tokens}, "
          f"embedding={answer.embedding_tokens}")
    print(f"  estimated cost: ${answer.estimated_cost_usd:.6f}")
    print("=" * 78 + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
