# Architecture

## Overview

```mermaid
flowchart TB
    subgraph Sources["Messy source data (synthetic)"]
        E[Supplier emails<br/>.eml / .txt]
        P[Scanned POs / packing slips<br/>image-only PDF]
        C[ERP exports<br/>JDE / Oracle / SAP / APAC CSV]
    end

    subgraph Storage["Azure Storage (keyless, MI)"]
        BU[(unstructured<br/>emails/ + pdfs/)]
        BS[(structured)]
    end

    subgraph Ingest["Ingestion (azd postprovision)"]
        N[normalize.py<br/>→ canonical records]
    end

    subgraph Search["Azure AI Search — ONE shared index"]
        IE[[Email pipeline<br/>SplitSkill → embed]]
        IP[[PDF pipeline<br/>Doc Intelligence Layout → embed]]
        IDX[(supplychain-index<br/>hybrid + semantic)]
    end

    subgraph AOAI["Azure OpenAI"]
        EMB[text-embedding-3-large]
        MINI[gpt-4.1-mini]
        FULL[gpt-4.1]
    end

    E --> BU
    P --> BU
    C --> N
    BU --> IE --> IDX
    BU --> IP --> IDX
    N -->|embed + push| IDX
    IE -.uses.-> EMB
    IP -.uses.-> EMB

    subgraph Consume["Consumption"]
        CS[Copilot Studio agent]
        API[REST API / CLI<br/>router → MINI or FULL]
    end

    IDX --> CS
    IDX --> API
    EMB --> API
    MINI --> API
    FULL --> API
```

## Components

| Layer | Service | SKU / mode | Notes |
| --- | --- | --- | --- |
| Storage | Azure Storage | Standard, `allowSharedKeyAccess: false` | Containers: `unstructured`, `structured`, `deployments` |
| Retrieval | Azure AI Search | Basic | `disableLocalAuth: true`, semantic ranker (free tier) |
| Embeddings + chat | Azure OpenAI | `text-embedding-3-large` (3072-dim), `gpt-4.1-mini`, `gpt-4.1` | `disableLocalAuth: true` |
| OCR | Azure AI Document Intelligence | `AIServices` kind (multi-service) | Used keylessly by the PDF skillset; required by the Layout skill |
| API host | Azure Functions | Flex Consumption (FC1) | Python 3.11, scale-to-zero |
| Secrets | Azure Key Vault | RBAC mode | Not used for service auth; available for operators |
| Observability | Log Analytics + App Insights | — | Function telemetry |

## Why two native pipelines

`DocumentIntelligenceLayoutSkill` supports PDF/JPEG/PNG/BMP/TIFF/DOCX/XLSX/PPTX/HTML
but **not** `.txt`/`.eml`. So unstructured data uses two indexers feeding the same
index:

- **Emails** → `SplitSkill` (page chunks, 2000/200) → `AzureOpenAIEmbeddingSkill`.
- **Scanned PDFs** → `DocumentIntelligenceLayoutSkill` (OCR + built-in chunking) →
  `AzureOpenAIEmbeddingSkill`.

Both use `indexProjections` with `skipIndexingParentDocuments` so only chunk-level
documents land in the index.

## Structured data path

Heterogeneous ERP CSVs are not a good fit for a native indexer (each has a different
schema and unit system). [ingestion/normalize.py](../ingestion/normalize.py) maps all
six schemas to one **canonical record**, converting units to liters/kg and resolving
product/distributor aliases. Records are embedded with the same embedding model and
**pushed** into the shared index with the **push API** — so structured and
unstructured content are retrieved together.

## Shared index schema (key fields)

| Field | Type | Purpose |
| --- | --- | --- |
| `id` | key | Stable per-chunk / per-row id |
| `content` | searchable text | Grounding text |
| `content_vector` | vector (3072) | `retrievable: false`, HNSW + AOAI vectorizer |
| `source_system` | filterable/facetable | e.g. `sap_ecc`, `email`, `jde` |
| `source_type` | filterable/facetable | `email`, `scanned_doc`, `erp_export` |
| `file_name`, `row_id`, `timestamp` | retrievable | **Auditability / citations** |
| `product`, `sku`, `region`, `country`, `distributor` | filterable | Structured facets |
| `quantity` (Double), `unit`, `transaction_type` | — | Normalized measures |

## Security posture (zero-trust friendly)

- **No keys or connection strings** in code, config, or app settings.
- **Managed Identity + Entra RBAC** for every service-to-service hop
  (Function → Search/OpenAI/Storage; Search → OpenAI/Document Intelligence/Storage).
- Role assignments are **least-privilege and per-resource** in
  [infra/modules/rbac.bicep](../infra/modules/rbac.bicep).
- The only inbound credential is the **Azure Functions key** for the REST API — an
  Azure-managed inbound API credential, not a service secret.
