"""
router.py  -  Cost-conscious model-routing stub.

Demonstrates WHERE a production "smart router" would live: classify each query as
simple or complex, then route to the cheapest model that can answer it well.
Simple/lookup questions go to gpt-4o-mini; complex/analytical questions escalate
to gpt-4o.

This is intentionally a transparent heuristic so the demo is explainable. See the
PRODUCTION NOTES block for where you would swap in a real classifier and attach a
chargeback / cost-allocation hook.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

# Approximate public list prices in USD per token (update to your contract!).
# Sources: Azure OpenAI pricing page. Kept as a constant so cost is VISIBLE.
PRICING_PER_TOKEN = {
    # NOTE: keep "-mini" families BEFORE their base family so _family_of() matches
    # the more specific name first (substring match).
    "gpt-4.1-mini": {"input": 0.40 / 1_000_000, "output": 1.60 / 1_000_000},
    "gpt-4.1": {"input": 2.00 / 1_000_000, "output": 8.00 / 1_000_000},
    "gpt-4o-mini": {"input": 0.15 / 1_000_000, "output": 0.60 / 1_000_000},
    "gpt-4o": {"input": 2.50 / 1_000_000, "output": 10.00 / 1_000_000},
    "text-embedding-3-large": {"input": 0.13 / 1_000_000, "output": 0.0},
    "text-embedding-3-small": {"input": 0.02 / 1_000_000, "output": 0.0},
}

# Signals that a question needs the stronger (more expensive) model.
_COMPLEX_PATTERNS = re.compile(
    r"\b(compare|trend|trends|forecast|why|analyz|analys|reconcile|discrepan|"
    r"across|aggregate|total|sum|breakdown|correlat|root cause|explain|"
    r"month over month|year over year|variance|all (sources|systems|regions))\b",
    re.IGNORECASE,
)


@dataclass
class RouteDecision:
    deployment_env: str   # name of the env var holding the chosen deployment
    deployment: str       # resolved deployment name
    model_family: str     # for pricing lookup
    tier: str             # "cheap" | "escalated"
    reason: str


def choose_model(query: str) -> RouteDecision:
    """Pick the cheapest viable model for this query.

    Heuristic signals for escalation:
      - the query matches an analytical/aggregation pattern, or
      - it is long (proxy for multi-part / complex reasoning).
    """
    mini = os.environ.get("AZURE_OPENAI_CHAT_MINI_DEPLOYMENT", "gpt-4.1-mini")
    full = os.environ.get("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4.1")

    is_complex = bool(_COMPLEX_PATTERNS.search(query)) or len(query.split()) > 40
    if is_complex:
        return RouteDecision(
            deployment_env="AZURE_OPENAI_CHAT_DEPLOYMENT", deployment=full,
            model_family=_family_of(full, default="gpt-4.1"), tier="escalated",
            reason="Query looks analytical/aggregative or long -> escalate to higher-tier model.",
        )
    return RouteDecision(
        deployment_env="AZURE_OPENAI_CHAT_MINI_DEPLOYMENT", deployment=mini,
        model_family=_family_of(mini, default="gpt-4.1-mini"), tier="cheap",
        reason="Simple lookup -> route to low-cost model.",
    )


def _family_of(deployment_name: str, default: str) -> str:
    """Map a deployment name to a pricing family (deployment names often equal the
    model name in this demo, but may differ in a real tenant)."""
    name = deployment_name.lower()
    for family in PRICING_PER_TOKEN:
        if family in name:
            return family
    return default


def estimate_cost(model_family: str, prompt_tokens: int, completion_tokens: int) -> float:
    p = PRICING_PER_TOKEN.get(model_family, {"input": 0.0, "output": 0.0})
    return prompt_tokens * p["input"] + completion_tokens * p["output"]


# ---------------------------------------------------------------------------
# PRODUCTION NOTES - where a real "smart router" + chargeback hook would go:
#
#   1. Replace the regex heuristic with a fast classifier (e.g., a small model,
#      a logistic-regression on embeddings, or a managed Azure AI Foundry router)
#      that predicts difficulty/intent and the cheapest model that meets a quality
#      bar (with optional semantic caching in front to avoid LLM calls entirely).
#
#   2. CHARGEBACK / COST ALLOCATION: after each call, emit a metered event
#      (caller id, business unit, model, prompt/completion tokens, $ cost) to
#      your FinOps sink - e.g., Application Insights custom metric, Event Hub,
#      or a usage table - so spend can be attributed and budgeted per team.
#      Tag the event with the RouteDecision.tier so you can report cheap-vs-
#      escalated traffic and tune routing thresholds over time.
# ---------------------------------------------------------------------------
