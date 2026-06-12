"""
run_ingestion.py  -  End-to-end ingestion orchestrator (runs in `azd up` postprovision).

    *** Processes SYNTHETIC demo data only. ***

Steps (all keyless - Entra ID + RBAC via DefaultAzureCredential):
  1. (optional) Generate synthetic data if it is missing.
  2. Upload unstructured blobs:
       emails -> <unstructured>/emails/   (metadata: source_system, source_type=email)
       pdfs   -> <unstructured>/pdfs/     (metadata: source_system, source_type=scanned_doc)
  3. Create/update the shared index.
  4. Create/update + run the EMAIL native pipeline (datasource -> skillset -> indexer).
  5. Create/update + run the PDF  native pipeline (Document Intelligence layout).
  6. Normalize the heterogeneous ERP CSVs, embed them, and PUSH into the SAME index.
  7. Print a verification summary (per-source document counts).

Requires these environment variables (azd writes them from the Bicep outputs):
  AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_INDEX_NAME
  AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
  AZURE_OPENAI_EMBEDDING_MODEL_NAME, AZURE_OPENAI_EMBEDDING_DIMENSIONS
  AZURE_STORAGE_BLOB_ENDPOINT, AZURE_STORAGE_ACCOUNT_ID,
  STORAGE_CONTAINER_UNSTRUCTURED
  AZURE_DOCINTEL_ENDPOINT, AZURE_DOCINTEL_DEPLOYED
"""
from __future__ import annotations

import os
import sys

from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.search.documents import SearchClient
from azure.storage.blob import BlobServiceClient, ContentSettings
from openai import AzureOpenAI

HERE = os.path.dirname(os.path.abspath(__file__))
DEFS = os.path.join(HERE, "definitions")
DATA = os.path.normpath(os.path.join(HERE, "..", "data", "generated"))

sys.path.insert(0, HERE)
from normalize import normalize_directory  # noqa: E402
from search_rest import SearchRestClient, load_template  # noqa: E402

AOAI_API_VERSION = "2024-10-21"
COGNITIVE_SCOPE = "https://cognitiveservices.azure.com/.default"


def _env(name: str, required: bool = True, default: str = "") -> str:
    val = os.environ.get(name, default)
    if required and not val:
        print(f"ERROR: required environment variable {name} is not set.")
        sys.exit(1)
    return val


def ensure_data():
    if not os.path.isdir(os.path.join(DATA, "csvs")):
        print("[1/7] Synthetic data not found - generating it now...")
        sys.path.insert(0, os.path.join(HERE, "..", "data"))
        import generate_data  # noqa
        generate_data.main()
    else:
        print("[1/7] Synthetic data already present - skipping generation.")


def upload_blobs(cred: DefaultAzureCredential) -> None:
    """Upload emails and PDFs under prefixes, tagging each with source metadata
    so the indexer can project source_system/source_type into the index."""
    print("[2/7] Uploading unstructured blobs (emails + scanned PDFs)...")
    blob_endpoint = _env("AZURE_STORAGE_BLOB_ENDPOINT")
    container = _env("STORAGE_CONTAINER_UNSTRUCTURED")
    svc = BlobServiceClient(account_url=blob_endpoint, credential=cred)
    cc = svc.get_container_client(container)

    def _upload(local_dir: str, prefix: str, source_system: str, source_type: str,
                content_type: str):
        if not os.path.isdir(local_dir):
            print(f"    (skip) {local_dir} not found")
            return 0
        n = 0
        for fname in sorted(os.listdir(local_dir)):
            with open(os.path.join(local_dir, fname), "rb") as fh:
                cc.upload_blob(
                    name=f"{prefix}/{fname}",
                    data=fh,
                    overwrite=True,
                    metadata={"source_system": source_system, "source_type": source_type},
                    content_settings=ContentSettings(content_type=content_type),
                )
            n += 1
        print(f"    uploaded {n} -> {container}/{prefix}/")
        return n

    _upload(os.path.join(DATA, "emails"), "emails",
            "EMAIL / SPREADSHEET (APAC)", "email", "text/plain")
    if _env("AZURE_DOCINTEL_DEPLOYED", required=False, default="true").lower() == "true":
        _upload(os.path.join(DATA, "pdfs"), "pdfs",
                "SCANNED DOCS (PO / packing / fax)", "scanned_doc", "application/pdf")
    else:
        print("    (skip) Document Intelligence not deployed - skipping PDFs")


def _common_subs() -> dict:
    return {
        "INDEX_NAME": _env("AZURE_SEARCH_INDEX_NAME"),
        "EMBED_DIMENSIONS": _env("AZURE_OPENAI_EMBEDDING_DIMENSIONS", default="3072"),
        "EMBED_DEPLOYMENT": _env("AZURE_OPENAI_EMBEDDING_DEPLOYMENT"),
        "EMBED_MODEL_NAME": _env("AZURE_OPENAI_EMBEDDING_MODEL_NAME"),
        "AOAI_ENDPOINT": _env("AZURE_OPENAI_ENDPOINT"),
        "STORAGE_RESOURCE_ID": _env("AZURE_STORAGE_ACCOUNT_ID"),
        "UNSTRUCTURED_CONTAINER": _env("STORAGE_CONTAINER_UNSTRUCTURED"),
        "DOCINTEL_ENDPOINT": _env("AZURE_DOCINTEL_ENDPOINT", required=False),
    }


def create_index(rest: SearchRestClient, subs: dict) -> None:
    print("[3/7] Creating/updating the shared search index...")
    index = load_template(os.path.join(DEFS, "index.json"), subs)
    # Drop first so schema changes (e.g. key-field analyzer) always apply cleanly.
    rest.delete("indexes", subs["INDEX_NAME"])
    rest.put("indexes", subs["INDEX_NAME"], index)


def run_native_pipeline(rest: SearchRestClient, subs: dict, *, label: str, query: str,
                        ds_name: str, ss_name: str, ix_name: str, skillset_file: str) -> str:
    print(f"[{label}] Configuring native pipeline ({query.rstrip('/')})...")
    ds = load_template(os.path.join(DEFS, "datasource.json"),
                       {**subs, "DATASOURCE_NAME": ds_name, "QUERY": query})
    rest.put("datasources", ds_name, ds)

    ss = load_template(os.path.join(DEFS, skillset_file), {**subs, "SKILLSET_NAME": ss_name})
    rest.put("skillsets", ss_name, ss)

    indexer_file = "indexer_pdfs.json" if "pdf" in skillset_file else "indexer_emails.json"
    ix = load_template(os.path.join(DEFS, indexer_file),
                       {**subs, "INDEXER_NAME": ix_name, "DATASOURCE_NAME": ds_name,
                        "SKILLSET_NAME": ss_name})
    rest.put("indexers", ix_name, ix)
    rest.run_indexer(ix_name)
    return rest.wait_for_indexer(ix_name)


def push_normalized_csvs(cred: DefaultAzureCredential, subs: dict) -> int:
    """Normalize heterogeneous ERP CSVs, embed `content`, and push to the shared index."""
    print("[6/7] Normalizing + embedding + pushing heterogeneous ERP CSVs...")
    records = normalize_directory(os.path.join(DATA, "csvs"))
    if not records:
        print("    no CSV records to push")
        return 0

    token_provider = get_bearer_token_provider(cred, COGNITIVE_SCOPE)
    aoai = AzureOpenAI(
        azure_endpoint=_env("AZURE_OPENAI_ENDPOINT"),
        azure_ad_token_provider=token_provider,
        api_version=AOAI_API_VERSION,
    )
    deployment = _env("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
    dims = int(_env("AZURE_OPENAI_EMBEDDING_DIMENSIONS", default="3072"))

    # Embed in batches to limit request count/cost.
    batch = 16
    for i in range(0, len(records), batch):
        chunk = records[i:i + batch]
        resp = aoai.embeddings.create(
            model=deployment, dimensions=dims,
            input=[r["content"] for r in chunk],
        )
        for rec, emb in zip(chunk, resp.data):
            rec["content_vector"] = emb.embedding
    print(f"    embedded {len(records)} canonical records")

    search = SearchClient(
        endpoint=_env("AZURE_SEARCH_ENDPOINT"),
        index_name=subs["INDEX_NAME"],
        credential=cred,
        retry_total=10, retry_backoff_factor=2, retry_backoff_max=20,
    )
    pushed = 0
    for i in range(0, len(records), 1000):
        result = search.upload_documents(documents=records[i:i + 1000])
        pushed += sum(1 for r in result if r.succeeded)
    print(f"    pushed {pushed}/{len(records)} documents to the index")
    return pushed


def verify(cred: DefaultAzureCredential, subs: dict) -> None:
    print("[7/7] Verification - document counts by source...")
    search = SearchClient(endpoint=_env("AZURE_SEARCH_ENDPOINT"),
                          index_name=subs["INDEX_NAME"], credential=cred,
                          retry_total=10, retry_backoff_factor=2, retry_backoff_max=20)
    total = search.get_document_count()
    print(f"    total documents in index: {total}")
    facets = search.search(search_text="*", facets=["source_system"], top=0)
    for f in (facets.get_facets() or {}).get("source_system", []):
        print(f"      - {f['value']}: {f['count']}")


def main() -> None:
    print("=== run_ingestion: SYNTHETIC supply-chain data -> Azure AI Search ===")
    cred = DefaultAzureCredential()
    subs = _common_subs()
    docintel_on = _env("AZURE_DOCINTEL_DEPLOYED", required=False, default="true").lower() == "true"

    ensure_data()
    upload_blobs(cred)

    rest = SearchRestClient(_env("AZURE_SEARCH_ENDPOINT"), cred)
    create_index(rest, subs)

    run_native_pipeline(rest, subs, label="4/7", query="emails/",
                        ds_name="emails-ds", ss_name="emails-ss", ix_name="emails-idxr",
                        skillset_file="skillset_emails.json")

    if docintel_on:
        run_native_pipeline(rest, subs, label="5/7", query="pdfs/",
                            ds_name="pdfs-ds", ss_name="pdfs-ss", ix_name="pdfs-idxr",
                            skillset_file="skillset_pdfs.json")
    else:
        print("[5/7] Document Intelligence not deployed - skipping PDF pipeline.")

    push_normalized_csvs(cred, subs)
    verify(cred, subs)
    print("=== ingestion complete ===")


if __name__ == "__main__":
    main()
