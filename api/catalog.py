"""
catalog.py  -  Source explorer for the UI.

Surfaces the "messy data, many sources" story straight from the shared Azure AI
Search index: how many documents came from each source system, what shape each
source is (email / scanned_doc / erp_csv), and a few sample documents so a viewer
can browse the raw heterogeneity that was unified into one index.

Keyless: DefaultAzureCredential -> the Function App's Managed Identity (Search
Index Data Reader). No keys are read.
"""
from __future__ import annotations

import os

from azure.core.credentials import TokenCredential
from azure.identity import DefaultAzureCredential
from azure.search.documents import SearchClient

# Human-friendly labels for the source_type taxonomy set during ingestion.
_TYPE_LABELS = {
    "email": "Supplier emails (free text)",
    "scanned_doc": "Scanned PDFs (OCR)",
    "erp_csv": "ERP CSV exports (normalized)",
}

_SAMPLE_SELECT = [
    "source_system", "source_type", "file_name", "row_id", "timestamp",
    "product", "sku", "region", "country", "distributor", "quantity", "unit",
    "transaction_type", "content",
]


class Catalog:
    def __init__(self, credential: TokenCredential | None = None):
        self.cred = credential or DefaultAzureCredential()
        endpoint = _require("AZURE_SEARCH_ENDPOINT")
        index_name = _require("AZURE_SEARCH_INDEX_NAME")
        self.search = SearchClient(endpoint=endpoint, index_name=index_name, credential=self.cred)

    def overview(self, samples_per_source: int = 2) -> dict:
        """Return totals, a breakdown by source_type, and per-source-system cards."""
        total = self.search.get_document_count()

        faceted = self.search.search(
            search_text="*", facets=["source_system,count:50", "source_type,count:20"], top=0,
        )
        facets = faceted.get_facets() or {}

        by_type = [
            {
                "source_type": f["value"],
                "label": _TYPE_LABELS.get(f["value"], f["value"]),
                "count": f["count"],
            }
            for f in facets.get("source_type", [])
        ]

        sources = []
        for f in facets.get("source_system", []):
            system = f["value"]
            samples = self._samples(system, samples_per_source)
            stype = samples[0]["source_type"] if samples else ""
            sources.append({
                "source_system": system,
                "count": f["count"],
                "source_type": stype,
                "type_label": _TYPE_LABELS.get(stype, stype),
                "samples": samples,
            })

        return {"total": total, "by_type": by_type, "sources": sources}

    def _samples(self, system: str, n: int) -> list[dict]:
        safe = system.replace("'", "''")  # OData literal escaping
        results = self.search.search(
            search_text="*",
            filter=f"source_system eq '{safe}'",
            select=_SAMPLE_SELECT,
            top=n,
        )
        out = []
        for d in results:
            out.append({
                "source_system": d.get("source_system", ""),
                "source_type": d.get("source_type", ""),
                "file_name": d.get("file_name", ""),
                "row_id": str(d.get("row_id", "") or ""),
                "timestamp": str(d.get("timestamp", "") or ""),
                "product": d.get("product", ""),
                "sku": d.get("sku", ""),
                "region": d.get("region", ""),
                "country": d.get("country", ""),
                "distributor": d.get("distributor", ""),
                "quantity": d.get("quantity", None),
                "unit": d.get("unit", ""),
                "transaction_type": d.get("transaction_type", ""),
                "snippet": (d.get("content") or "")[:300],
            })
        return out


def _require(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val
