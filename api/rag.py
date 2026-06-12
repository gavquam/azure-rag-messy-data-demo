"""
rag.py  -  "Under the hood" RAG core that calls Azure OpenAI + Azure AI Search
DIRECTLY (no Copilot UI) and returns an AUDITABLE, cited answer.

Flow:
  1. Embed the user question (Azure OpenAI embeddings)  -> shows embedding cost.
  2. Hybrid retrieval (keyword + vector) + semantic ranking over the shared index.
  3. Build a grounded prompt that forces the model to cite numbered sources.
  4. Route to a cost-appropriate chat model (see router.py) and call it.
  5. Return the answer, the citations (file/system/row/timestamp), token usage,
     and an estimated $ cost so spend is visible per call.

All auth is keyless: DefaultAzureCredential -> Managed Identity in Azure, or your
`az login` identity locally. No API keys are read or stored.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.search.documents import SearchClient
from azure.search.documents.models import QueryType, VectorizedQuery
from openai import AzureOpenAI

import router

AOAI_API_VERSION = "2024-10-21"
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"

# Fields we retrieve for grounding + citations (content_vector is NOT retrievable).
_SELECT = [
    "id", "content", "source_system", "source_type", "file_name", "row_id",
    "timestamp", "product", "sku", "region", "country", "distributor",
    "quantity", "unit", "transaction_type",
]


@dataclass
class Citation:
    ref: int
    source_system: str
    source_type: str
    file_name: str
    row_id: str
    timestamp: str
    snippet: str


@dataclass
class Answer:
    question: str
    answer: str
    citations: list[Citation] = field(default_factory=list)
    model: str = ""
    route_tier: str = ""
    route_reason: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0
    estimated_cost_usd: float = 0.0

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer,
            "citations": [c.__dict__ for c in self.citations],
            "model": self.model,
            "routing": {"tier": self.route_tier, "reason": self.route_reason},
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "embedding_tokens": self.embedding_tokens,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
            },
        }


_SYSTEM_PROMPT = (
    "You are a supply-chain analyst assistant. Answer ONLY from the numbered "
    "sources provided. Every factual statement MUST cite its source using the "
    "bracketed number, e.g. [1]. If the sources do not contain the answer, say "
    "you don't have enough information. Be concise. Note that source data comes "
    "from heterogeneous systems (JD Edwards, Oracle, SAP, APAC spreadsheets, "
    "scanned documents, and emails); quantities have been normalized to liters or kg."
)


class RagEngine:
    def __init__(self, credential: TokenCredential | None = None):
        self.cred = credential or DefaultAzureCredential()
        self.search_endpoint = _require("AZURE_SEARCH_ENDPOINT")
        self.index_name = _require("AZURE_SEARCH_INDEX_NAME")
        self.aoai_endpoint = _require("AZURE_OPENAI_ENDPOINT")
        self.embed_deployment = _require("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
        self.embed_dims = int(os.environ.get("AZURE_OPENAI_EMBEDDING_DIMENSIONS", "3072"))
        self.embed_family = router._family_of(self.embed_deployment, "text-embedding-3-large")

        token_provider = get_bearer_token_provider(self.cred, COGNITIVE_SCOPE)
        self.aoai = AzureOpenAI(
            azure_endpoint=self.aoai_endpoint,
            azure_ad_token_provider=token_provider,
            api_version=AOAI_API_VERSION,
        )
        self.search = SearchClient(
            endpoint=self.search_endpoint, index_name=self.index_name, credential=self.cred,
        )

    # -- step 1: embed the query -------------------------------------------
    def _embed(self, text: str) -> tuple[list[float], int]:
        resp = self.aoai.embeddings.create(
            model=self.embed_deployment, input=[text], dimensions=self.embed_dims,
        )
        tokens = resp.usage.prompt_tokens if resp.usage else 0
        return resp.data[0].embedding, tokens

    # -- step 2: hybrid + semantic retrieval -------------------------------
    def _retrieve(self, query: str, vector: list[float], k: int) -> list[dict]:
        vq = VectorizedQuery(vector=vector, k_nearest_neighbors=k, fields="content_vector")
        results = self.search.search(
            search_text=query,                # keyword (BM25) leg
            vector_queries=[vq],              # vector leg -> hybrid
            query_type=QueryType.SEMANTIC,    # semantic re-ranking
            semantic_configuration_name="semantic-config",
            select=_SELECT,
            top=k,
        )
        return list(results)

    # -- steps 3-5: ground, route, generate --------------------------------
    def ask(self, question: str, top_k: int = 6) -> Answer:
        vector, embed_tokens = self._embed(question)
        docs = self._retrieve(question, vector, top_k)

        citations: list[Citation] = []
        context_blocks: list[str] = []
        for i, d in enumerate(docs, start=1):
            snippet = (d.get("content") or "")[:500]
            citations.append(Citation(
                ref=i,
                source_system=d.get("source_system", ""),
                source_type=d.get("source_type", ""),
                file_name=d.get("file_name", ""),
                row_id=d.get("row_id", "") or "",
                timestamp=str(d.get("timestamp", "") or ""),
                snippet=snippet,
            ))
            context_blocks.append(
                f"[{i}] (system={d.get('source_system','')}, file={d.get('file_name','')}, "
                f"row={d.get('row_id','') or 'n/a'}, time={d.get('timestamp','') or 'n/a'})\n{snippet}"
            )

        decision = router.choose_model(question)
        user_prompt = (
            f"Question: {question}\n\nNumbered sources:\n" + "\n\n".join(context_blocks)
            + "\n\nAnswer with inline [n] citations."
        )
        completion = self.aoai.chat.completions.create(
            model=decision.deployment,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            max_tokens=600,
        )
        usage = completion.usage
        prompt_tokens = usage.prompt_tokens if usage else 0
        completion_tokens = usage.completion_tokens if usage else 0

        cost = (
            router.estimate_cost(decision.model_family, prompt_tokens, completion_tokens)
            + router.estimate_cost(self.embed_family, embed_tokens, 0)
        )
        return Answer(
            question=question,
            answer=completion.choices[0].message.content or "",
            citations=citations,
            model=decision.deployment,
            route_tier=decision.tier,
            route_reason=decision.reason,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            embedding_tokens=embed_tokens,
            estimated_cost_usd=cost,
        )


def _require(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val
