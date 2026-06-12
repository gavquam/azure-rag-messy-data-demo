# Grounding a Copilot Studio agent on the index

This guide wires a **Copilot Studio** agent to the same `supplychain-index` that the
API uses. Two options are covered:

- **Option A — Native Azure AI Search knowledge source** (recommended, lowest effort).
- **Option B — Custom connector** that calls the REST `/ask` API (full control over
  routing, citations, and cost reporting).

> **No Copilot Studio license?** Use the **Azure AI Foundry managed agent** instead
> — it's Azure-native, deployed automatically by `azd up`, and grounds on the same
> index with citations. See [FOUNDRY.md](FOUNDRY.md).

> Prerequisite: `azd up` has completed and the index is populated. Note these values
> from `azd env get-values`:
> `AZURE_SEARCH_ENDPOINT`, `AZURE_SEARCH_INDEX_NAME` (`supplychain-index`),
> `SERVICE_API_ENDPOINT`.

---

## Option A — Native Azure AI Search knowledge source

1. Go to [https://copilotstudio.microsoft.com](https://copilotstudio.microsoft.com)
   and select your environment.
2. **Create → New agent**. Give it a name (e.g. *Supply Chain Assistant*) and a
   description. Click **Create**.
3. Open the agent → **Knowledge** tab → **+ Add knowledge**.
4. Choose **Azure AI Search**.
5. Enter the connection details:
   - **Azure AI Search endpoint**: value of `AZURE_SEARCH_ENDPOINT`.
   - **Index name**: `supplychain-index`.
   - **Authentication**: sign in with an account that has the
     **Search Index Data Reader** role on the search service (the deploying user is
     granted this by [infra/modules/rbac.bicep](../infra/modules/rbac.bicep); grant
     other makers as needed).
6. Map the response fields:
   - **Content field**: `content`
   - **Title field**: `title` (or `file_name`)
   - **Citation/URL field**: `file_name`
7. Save the knowledge source and **enable** it.
8. In the agent's **Settings → Generative AI**, set the orchestration to
   **Generative** so it grounds answers and returns citations.
9. **Test** in the right-hand pane with the sample questions below.

---

## Option B — Custom connector (calls the `/ask` REST API)

Use this when you want the agent to surface the **model routing** and
**estimated cost** that the API computes, or to keep all RAG logic server-side.

### 1. Get a function key

```pwsh
az functionapp keys list -g <resource-group> -n <function-name> --query functionKeys.default -o tsv
```

### 2. Create the custom connector

1. In [Power Apps](https://make.powerapps.com) (same environment as Copilot Studio):
   **Data → Custom connectors → + New custom connector → Import an OpenAPI file**.
2. Upload [docs/openapi.yaml](openapi.yaml).
3. On the **General** tab, set **Host** to your Function hostname (the value of
   `SERVICE_API_ENDPOINT` without `https://`) and **Base URL** to `/api`.
4. On the **Security** tab, choose **API Key**, parameter name `x-functions-key`,
   location **Header**.
5. **Create connector**, then **Test** with a connection using the function key from
   step 1 and a body like `{"question":"How much HydraLube HD-150 is on hand?"}`.

### 3. Add it to the agent as a tool

1. Open your agent → **Tools → + Add a tool → Custom connector**.
2. Select the **Supply Chain RAG API** connector → the **ask** action.
3. Provide instructions, e.g.: *"When the user asks about inventory, orders, sell-in,
   sell-out, shortages, or supplier communications, call the `ask` action with their
   question and present the answer with its citations."*
4. **Test** in the pane.

---

## Five sample questions (should return cited answers)

1. *Which distributor reported a shortage of CoolFlow CF-72?*
2. *How much HydraLube HD-150 is on hand across all systems?*
3. *Summarize the scanned packing slip purchase order for GreaseMax.*
4. *Compare sell-in versus sell-out for the APAC region.*
5. *What original units did the SAP S4 inventory use for ThermShield before normalization?*

Each answer should cite the originating **source system / file / row**, demonstrating
that messy structured and unstructured data are grounded together and remain
**auditable**.
