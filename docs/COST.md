# Cost

This PoC is deliberately engineered to be **inexpensive to run** and to make spend
**visible per request**. Pricing below is **approximate public list price** — always
confirm against your own Azure agreement and region. Update the constants in
[api/router.py](../api/router.py) (`PRICING_PER_TOKEN`) to match your contract.

## Resource costs (idle / low-traffic PoC)

| Resource | SKU / mode | Cost driver |
| --- | --- | --- |
| Azure AI Search | **Basic** | Fixed hourly (the main standing cost). Semantic ranker uses the **free** tier. |
| Azure Functions | **Flex Consumption (FC1)** | Scale-to-zero; pay per execution + memory. ~$0 idle. |
| Azure OpenAI | Pay-as-you-go tokens | Only when ingesting/querying (see below). |
| Document Intelligence | Pay-as-you-go pages | Only during ingestion of the 6 scanned PDFs. |
| Storage / Log Analytics / App Insights | Consumption | Negligible at PoC scale. |

> The dominant standing cost is the **Basic Search service**. To minimize cost
> between demos, run `azd down --purge` and redeploy when needed.

## Per-token model pricing (approximate, USD)

| Model | Input / 1M tokens | Output / 1M tokens |
| --- | --- | --- |
| `gpt-4.1-mini` | $0.40 | $1.60 |
| `gpt-4.1` | $2.00 | $8.00 |
| `text-embedding-3-large` | $0.13 | — |

## One-time ingestion cost

The synthetic corpus is tiny (20 emails, 6 scanned PDFs, ~240 ERP rows). Embedding
the entire corpus with `text-embedding-3-large` costs a fraction of a cent. The
scanned-PDF OCR runs Document Intelligence on 6 pages — also negligible.

## Cost-conscious model routing (Capability 2)

The API does **not** send every question to the expensive model. The router in
[api/router.py](../api/router.py) classifies each query and picks the cheapest model
that can answer it well:

- **Simple lookups** (e.g. *"How much HydraLube HD-150 is on hand?"*) → `gpt-4.1-mini`.
- **Analytical / multi-part** questions (compare, trend, reconcile, "across all
  systems", long queries) → escalate to `gpt-4.1`.

Every `/ask` response includes the **model used**, the **routing reason**, **token
usage**, and an **estimated cost**, so spend is transparent and attributable.

### Illustrative per-call cost

| Scenario | Model | ~Prompt | ~Completion | ~Cost |
| --- | --- | --- | --- | --- |
| Simple lookup | `gpt-4.1-mini` | 1,000 | 200 | ~$0.00072 |
| Analytical | `gpt-4.1` | 1,000 | 200 | ~$0.0036 |

Routing simple traffic to `gpt-4.1-mini` is roughly **5× cheaper** per call than
always using `gpt-4.1`.

## Production notes

`router.py` is a transparent heuristic on purpose. In production you would:

- Replace the regex heuristic with a lightweight classifier (or a small model) and
  a confidence threshold.
- Emit token/cost metrics to Application Insights and attach a **chargeback /
  cost-allocation** dimension (tenant, team, or cost center) per request.
- Consider Provisioned Throughput Units (PTUs) if sustained volume justifies it.
