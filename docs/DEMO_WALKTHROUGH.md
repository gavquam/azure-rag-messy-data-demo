# Guided Walkthrough — "Messy Data, Many Sources"

A hands-on tour of this environment, written as a **guided tour** with numbered
stops. Each stop has:

- **Do** — the exact clicks / commands.
- **Why / trade-offs** — the design rationale, pros and cons, and how you'd do it
  differently depending on your requirements.

> Tip: Open this file in VS Code and hit `Ctrl+Shift+V` to render it side-by-side
> while you work through it.

---

## At a glance

| | |
| --- | --- |
| **Story** | Ground an AI assistant on *messy, heterogeneous* supply-chain data (emails, scanned PDFs, six different ERP CSV schemas) in **one** Azure AI Search index, then consume it two ways. |
| **Capability 1** | Conversational agent on the index — an **Azure AI Foundry multi-agent UI** (orchestrator + specialists, Azure-native, no Copilot Studio license) *or* **Copilot Studio** (low-code). |
| **Capability 2** | **API-first** RAG (CLI + Azure Functions REST API) with auditable citations, model routing, and per-call cost. |
| **Auth** | 100% **keyless** — Managed Identity + Entra RBAC everywhere. |
| **Deploy** | One command: `azd up`. |
| **Run time** | ~20–30 min full tour; ~10 min if infra is already deployed. |

### Capture your deployment's values

This walkthrough uses placeholders for anything that is unique to *your* subscription.
After `azd up` completes, grab your own values once and reuse them throughout:

```pwsh
# Endpoints and names from your deployment
azd env get-values | Select-String "AZURE_SEARCH_ENDPOINT|SERVICE_API_ENDPOINT|AZURE_OPENAI_ENDPOINT|AZURE_AI_PROJECT_ENDPOINT"

# Reusable shell variables (used by every command below)
$base = azd env get-value SERVICE_API_ENDPOINT          # https://<your-func>.azurewebsites.net
$rg   = azd env get-value AZURE_RESOURCE_GROUP          # your resource group
$func = ([uri]$base).Host.Split('.')[0]                 # your Function App name
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
```

What's **deterministic** across every deploy (safe to expect): the index name
`supplychain-index`, the synthetic corpus of **266 documents** (240 normalized ERP
rows + 20 emails + 6 OCR'd scanned PDFs), and the default models `gpt-4.1`,
`gpt-4.1-mini`, and `text-embedding-3-large` (3072-dim). What's **unique to you**:
the resource group name, the random resource-name suffix, and the Function/Foundry
hostnames — always read those from `azd env`.

> **Note on models:** the default deployment uses the **`gpt-4.1` family** (`gpt-4.1`
> + `gpt-4.1-mini`). Conceptually this is just "a cheap model and a stronger model" —
> if you swap in a different pair (e.g. `gpt-4o` / `gpt-4o-mini`), update
> [api/router.py](../api/router.py) and the bicep model params; the demo logic is
> identical.

---

## Pre-flight checklist (do this before a live session)

**Do:**

```pwsh
# 1. Confirm you're logged in to the right tenant/subscription
az account show --query "{name:name, id:id}" -o table
azd auth login --check-status

# 2. Confirm the environment is provisioned and healthy
azd env get-values | Select-String "AZURE_SEARCH_ENDPOINT|SERVICE_API_ENDPOINT|AZURE_OPENAI_ENDPOINT"

# 3. Set the reusable variables (see "Capture your deployment's values" above)
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv

# 4. Warm the Function (Flex Consumption scales to zero -> first call is cold)
Invoke-RestMethod "$base/api/health"      # -> {"status":"ok"}

# 5. Pre-run ONE question so the model + index are warm and you've seen the output
$body = @{ question = "Which distributor reported a shortage of CoolFlow CF-72?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/api/ask?code=$key" -ContentType "application/json" -Body $body

# 6. (Capability 1) Confirm the Foundry agents exist and warm the UI
Invoke-RestMethod "$base/api/sources?code=$key" | Out-Null   # source explorer data
$ac = @{ question = "Compare sell-in versus sell-out for the APAC region."; mode = "orchestrated" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/api/agent/chat?code=$key" -ContentType "application/json" -Body $ac
Start-Process "$base/api/ui?code=$key"   # opens the demo UI in your browser
```

**Why:** A cold Function + cold model is the #1 cause of an awkward 10-second pause
on your first live question. Warming avoids it. Having `$key` and `$base` already in
the shell keeps your commands short and readable.

**Tabs/windows to have open:**

1. VS Code on this repo.
2. A PowerShell terminal in the repo root (already warmed).
3. Azure Portal → your resource group.
4. **The demo UI** — `$base/api/ui?code=<key>` (Stop 10).
5. (If demoing the Copilot Studio alt) `https://copilotstudio.microsoft.com`.

---

## Stop 1 — Frame the problem (no screen needed, ~2 min)

Every enterprise has the same problem: the data that would make an AI assistant
genuinely useful is *messy and scattered*. Some of it is free-text emails. Some is
**scanned paper** — image-only PDFs with no text layer. And the structured data lives
in three, four, five different systems — JD Edwards, Oracle, SAP — each with its own
column names, date formats, and units. Gallons here, liters there, drums somewhere
else.

The naive approach is to build a separate bot per system. This environment shows the
alternative: unifying **all** of it into one searchable, *auditable* knowledge layer,
and then consuming it two different ways — a low-code/conversational agent and a
full-control API. Same index underneath both.

**Why / trade-offs:**
- **One index vs. many:** one index makes cross-source questions ("how much is on
  hand *across all systems*") trivial and keeps retrieval simple. The con is you
  must normalize schemas up front. If sources are truly unrelated, separate indexes
  (or a federated query) can be cleaner.
- **Build vs. buy:** for some customers, an out-of-the-box connector (e.g., Microsoft
  365 Copilot Graph connectors) is enough. This shows the *build* path because it
  gives control over chunking, citations, routing, and cost — the things enterprises
  ask about once a POC gets real.

---

## Stop 2 — Tour the repo in VS Code (~3 min)

**Do:** In the VS Code Explorer, expand the top-level folders and look at each.

```
infra/        Bicep IaC (subscription scope -> one resource group)
data/         Synthetic data generator (emails, scanned PDFs, ERP CSVs)
ingestion/    Index + skillset + indexer defs, normalization, orchestrator
api/          REST API (Functions) + CLI + model router (Capability 2)
scripts/      azd postprovision ingestion hooks
docs/         Architecture, Copilot Studio guide, cost, OpenAPI spec
azure.yaml    azd project definition (services + hooks)
```

The whole thing is one `azd` project. Infrastructure is Bicep, the data and ingestion
are Python, the API is an Azure Function. The important part: it's *reproducible*. One
command stands up everything, generates the data, ingests it, and deploys the API.
Nothing is clicked together by hand, so it's reviewable in a PR and re-deployable in
any subscription.

**Why / trade-offs:**
- **azd** gives you a single, opinionated lifecycle (`up` / `deploy` / `down`) and
  a clean dev-to-cloud story. The alternative — raw `az deployment` + manual scripts
  — is more flexible but less turnkey for a POC.
- **Bicep vs. Terraform:** Bicep is native and needs no state backend, which is
  great for demos. For multi-cloud or existing-Terraform shops, this same topology
  generates fine in Terraform.

---

## Stop 3 — Show "the mess" (the synthetic data) (~3 min)

**Do:** Open `data/generated/` and open one example from each kind:

- `data/generated/emails/email_05.txt` — free-text supplier email.
- `data/generated/pdfs/` — open a PDF; **scroll/zoom** to show it's a *scanned image*
  (try to select text — you can't).
- `data/generated/csvs/jde_inventory.csv` and `csvs/sap_s4_inventory.csv` **side by
  side** — note the *different column names, date formats, and units*.

> `data/generated/` is created by `azd up` (or by running `data/generate_data.py`
> directly); it isn't checked into the repo.

Everything here is clearly synthetic — generated locally by `generate_data.py`, and
every record carries a `SYNTHETIC SAMPLE DATA` banner. No real customer data.

The mess is on purpose: an email just says "we're short on CoolFlow" in prose. A PDF
is a *picture* of a packing slip — there's no text to extract without OCR. And two ERP
exports describe the same concept — inventory — but JD Edwards uses Julian dates and
cryptic item codes, while SAP uses a totally different schema and reports in drums and
pounds.

**Why / trade-offs:**
- **Synthetic data** keeps the demo safe and reproducible. The con is it can look
  "too clean" — so the generator deliberately injects typos, alias names, and unit
  chaos.
- For realism, swap `generate_data.py` for a sample of *your* redacted exports; the
  ingestion path doesn't change.

---

## Stop 4 — The infrastructure & security posture (~3 min)

**Do:** Open `infra/main.bicep`, then `infra/modules/rbac.bicep`.

Two things to notice. First, **keyless everywhere**. Search talks to OpenAI, Storage,
and Document Intelligence using its **Managed Identity** and Entra RBAC — not keys.
The Function talks to Search and OpenAI the same way. There are *no connection strings
or API keys* in code, config, or app settings. The only inbound credential in the
whole system is the Azure Functions key on the REST endpoint, and that's an
Azure-managed front-door credential, not a service secret.

Second, the role assignments are **least-privilege and per-resource** — you can read
every grant in one file, `rbac.bicep`. That's exactly what a security review wants to
see.

**Why / trade-offs:**
- **Managed Identity vs. keys:** MI removes secret sprawl and rotation pain, and is
  the zero-trust default. The con is local dev needs `az login` (DefaultAzureCredential
  falls back to your identity) and RBAC propagation can take a minute after deploy.
- **`disableLocalAuth: true`** on Search and OpenAI hard-blocks key auth. Some teams
  keep keys enabled during early dev for speed — this shows the *hardened* end state.
- **One resource group:** simple to reason about and tear down. Enterprises with
  landing zones will split networking / data / app across RGs and subscriptions.

> **Region note worth mentioning:** Search may land in a different region from the
> other services (a capacity workaround when a region is constrained). That proves the
> keyless, public-endpoint design works **cross-region** without private networking.
> If you need network isolation, the alternative is Private Endpoints + a VNet, which
> this Bicep can be extended to do.

---

## Stop 5 — The one-command deploy (~2 min; *narrate, don't run live*)

**Do:** Show `azure.yaml` and the deploy section of `README.md`. If you kept a deploy
log, show its tail to prove it succeeded.

The entire environment is one command: `azd up`. It provisions all the resources, then
a **postprovision hook** generates the synthetic data and runs the end-to-end
ingestion, and finally it deploys the API. Run it ahead of time so you're demoing
against a warm, populated environment.

**Why / trade-offs:**
- **Don't run `azd up` live.** Provisioning + model deployment + ingestion takes
  several minutes and is a momentum-killer. Deploy beforehand instead.
- **Hooks** keep "deploy" and "load data" as one motion — great for demos and
  ephemeral environments. In production you'd usually split infra (CI/CD) from data
  loading (a scheduled or event-driven pipeline) so redeploys don't re-ingest.

---

## Stop 6 — The ingestion pipeline (~4 min)

**Do:** Open `ingestion/run_ingestion.py` (the 7-step orchestrator) and
`ingestion/definitions/` (the `index.json`, `skillset_emails.json`,
`skillset_pdfs.json`). Optionally open `ingestion/normalize.py`.

Three ingestion paths feed **one** index:

1. **Emails** use a native AI Search indexer: a `SplitSkill` chunks the text, then
   an embedding skill vectorizes each chunk.
2. **Scanned PDFs** use a second native indexer with the **Document Intelligence
   Layout skill** — that's the OCR that turns a picture of a packing slip into
   structured text — then the same embedding skill.
3. **The ERP CSVs** can't be a native indexer because every system has a different
   schema. So `normalize.py` maps all six into **one canonical record** — converting
   gallons and drums and pounds into liters and kilograms, resolving product and
   distributor aliases — then we embed and **push** those rows into the same index.

Every record keeps `source_system`, `file_name`, `row_id`, and `timestamp`. That's
what makes the answers **auditable** later.

**Why / trade-offs:**
- **Two native pipelines** exist because `DocumentIntelligenceLayoutSkill` supports
  PDF/Office/image formats but **not** `.txt`/`.eml`. Splitting by format keeps each
  skillset simple.
- **Native indexer (pull) vs. push API:** indexers are great for blob-backed,
  same-shape content and give you change tracking for free. The push API is the right
  call for heterogeneous, pre-transformed records. We use both, deliberately.
- **Integrated vectorization** (embedding inside the skillset) means you don't run a
  separate embedding job for unstructured data — fewer moving parts. The con is less
  control over batching/cost than a custom pipeline.
- **Chunking (2000/200)** is a tunable. Bigger chunks = fewer vectors but coarser
  retrieval; smaller = finer grounding but more cost. Tune per corpus.

> **Live-able command** (safe, ~1 min, idempotent) if you want to *show* ingestion:
> ```pwsh
> azd env get-values | ForEach-Object { if ($_ -match '^([A-Za-z0-9_]+)="?(.*?)"?$') { [Environment]::SetEnvironmentVariable($matches[1], $matches[2]) } }
> .\.venv-ingest\Scripts\python.exe ingestion\run_ingestion.py
> ```
> It re-creates the index and re-loads all 266 docs, printing a per-source count at
> the end. Good for proving reproducibility; skip if you're tight on time.

---

## Stop 7 — Azure Portal: see the unified index (~3 min)

**Do:**
1. Portal → your resource group → click the Search service (`srch-…`).
2. **Search management → Indexes** → click `supplychain-index`. Note the
   **document count (266)** and the field list (`content`, `content_vector`,
   `source_system`, `file_name`, `row_id`, …).
3. Click **Search explorer**. Run an empty query (`*`) to show mixed results.
4. Add a facet/filter to prove sources coexist, e.g. in the query string:
   `search=CoolFlow&$select=source_system,file_name,content&$top=5`
5. (Optional) **Indexers** → show `emails-idxr` and `pdfs-idxr` both **Succeeded**.

Here's the payoff of stop 6: a single index with 266 documents — 240 normalized ERP
rows, 20 emails, and 6 OCR'd scanned PDFs — all queryable together. Each hit carries
its origin: the source system, the file, the row. When the assistant answers, it can
point right back here.

**Why / trade-offs:**
- **Search Explorer** is the most convincing "it's real, not smoke" moment — the data
  is visibly unified and tagged.
- **Semantic ranker** is enabled (free tier). It re-ranks results for relevance.
  Great quality bump for low cost; the free tier has a monthly query ceiling, so for
  high volume you'd move to the billed tier.
- **Basic SKU** keeps the POC cheap. Production scale (replicas for QPS, partitions
  for size, HA) needs Standard.

---

## Stop 8 — Capability 2: API-first RAG (the "under the hood" story) (~5 min)

This is the centerpiece. Two ways to show it — pick based on audience.

### 8a. The CLI (best for a developer audience)

**Do:**
```pwsh
# one-time: load env + activate the api venv
azd env get-values > .env
cd api
..\.venv\Scripts\Activate.ps1          # or: python -m venv .venv ; .\.venv\Scripts\Activate.ps1 ; pip install -r requirements.txt

# a simple, cheap-tier question
python query_cli.py "Which distributor reported a shortage of CoolFlow CF-72?"

# a complex question -> watch it ESCALATE to the stronger model
python query_cli.py "Compare sell-in versus sell-out for the APAC region across all systems."

# raw JSON (show the full contract)
python query_cli.py --json "How much HydraLube HD-150 is on hand across all systems?"
cd ..
```

### 8b. The REST API (best for an integrator / platform audience)

**Do:**
```pwsh
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv

$body = @{ question = "Summarize any emails or scanned documents that mention delays, shortages, or quality complaints, and cite the source." } | ConvertTo-Json
$resp = Invoke-RestMethod -Method Post -Uri "$base/api/ask?code=$key" -ContentType "application/json" -Body $body
$resp.answer
$resp.citations | ForEach-Object { "[$($_.ref)] $($_.source_system) / $($_.file_name)" }
"$($resp.model)  |  tier=$($resp.routing.tier)  |  `$$($resp.usage.estimated_cost_usd)"
```

This is the same engine as the CLI, just behind HTTP so any tool — or a Copilot Studio
custom connector — can call it. The response isn't just an answer. It's an answer with
**numbered citations** back to the exact source system and file, the **model** that was
chosen, **token counts**, and an **estimated dollar cost** for that single call. That's
the difference between a chatbot and something an enterprise can actually govern.

**Two killer points to demonstrate:**
1. **Cross-source grounding:** the "delays / shortages / complaints" question pulls
   from the **emails**, while "how much on hand across all systems" aggregates the
   **structured ERP** rows — same API, same index.
2. **Auditability:** every claim has a `[n]` that maps to `source_system / file / row /
   timestamp`. Open the cited file in `data/generated/` to prove the citation is real.

**Why / trade-offs:**
- **API-first vs. pure low-code:** building the RAG loop yourself (embed → hybrid
  retrieve → semantic rank → grounded prompt → cite) gives total control over prompt,
  citation format, routing, and cost telemetry. The con is you own that code. Copilot
  Studio (Stop 11) trades some control for near-zero code.
- **Function key auth** is fine for service-to-service and demos. For user-facing
  apps you'd front this with Entra ID (Easy Auth) or APIM, not a shared key.
- **Flex Consumption** Functions scale to zero (cheap, but cold starts) — hence the
  warm-up in the checklist. For steady traffic, a pre-warmed/Premium plan removes
  cold starts at higher cost.

---

## Stop 9 — Model routing & cost (~3 min)

**Do:** Open `api/router.py`. Show `_COMPLEX_PATTERNS`, `choose_model`, and
`PRICING_PER_TOKEN`. Re-point at the two CLI outputs from Stop 8 (one `cheap`, one
`escalated`).

Cost is a first-class citizen here. A simple lookup goes to the **cheap** model. A
question that says "compare", "across all systems", "trend", "reconcile" — or is just
long — **escalates** to the stronger model. You can see this live: the lookup runs on
`gpt-4.1-mini`; the comparison escalates to `gpt-4.1`. Each response reports the tier,
the tokens, and the estimated cost, so spend is visible per call.

**Why / trade-offs:**
- **Transparent regex heuristic** is intentional — it's *explainable*. The code's
  `PRODUCTION NOTES` block calls out the real-world upgrade path: a fast classifier
  (small model or logistic regression on embeddings, or a managed Foundry router) plus
  **semantic caching** to skip the LLM entirely for repeat questions.
- **Chargeback hook:** the notes also show where you'd emit a metered event (caller,
  business unit, model, tokens, cost) to App Insights / Event Hub for FinOps
  attribution. Cost allocation is a frequent enterprise ask.
- **Cost shown is list price**, hard-coded as a constant so it's visible; a real
  deployment plugs in your contract pricing.

---

## Stop 10 — Capability 1 (Azure-native): the Foundry multi-agent UI (~6 min)

> **This is the headline "wow" moment.** It's the conversational pattern, fully on
> Azure (no Copilot Studio license), driven by a single-page UI the Function App
> serves at **`/api/ui`** — backed by an **orchestrator + two specialist agents** in
> Azure AI Foundry, all grounding on the *same* `supplychain-index`. Full reference:
> [FOUNDRY.md](FOUNDRY.md).

**Do:** Open the UI (key in the URL so it just works):

```pwsh
$base = azd env get-value SERVICE_API_ENDPOINT
$rg   = azd env get-value AZURE_RESOURCE_GROUP
$func = ([uri]$base).Host.Split('.')[0]
$key  = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv
Start-Process "$base/api/ui?code=$key"
```

Walk the four tabs, top to bottom:

1. **Chat** — ask the **orchestrator** a cross-source question, e.g.
   *"Does the emailed CoolFlow CF-72 shortage match what the ERP systems show on
   hand?"* Note the response: the answer, the **specialists that fired**
   (unstructured + structured), latency, token/cost estimate, and **citations**.
2. **Guided query** — pick a question template + product (no schema knowledge
   needed) and run it. Good for the "a business user could drive this" point.
3. **Compare** — run one question **single agent vs. orchestrated, side by side**,
   and read off the **latency and estimated cost** difference. This makes the
   orchestration trade-off visible on screen.
4. **Source explorer** — show the per-source-system cards (counts + sample docs)
   so the audience *sees* the heterogeneity the agents are reconciling.

Same index as the API, but now consumed as a *conversation* — and entirely inside
Azure AI Foundry, no Copilot Studio license required. Behind this page there isn't one
agent, there are three: an **orchestrator** that reads the question and decides which
kind of source it needs, and two **specialist** sub-agents it calls as tools — one for
the messy unstructured stuff (emails, OCR'd scans) and one for the normalized ERP rows.
The "agents used" line is the orchestrator showing its work. The Compare tab puts a
single do-everything agent next to the orchestrated team so you can see the latency and
cost trade-off, not just assert it. And every answer still carries citations back to
the source system and file.

**Why / trade-offs:**
- **Connected-agent (orchestrator + specialists) vs. one agent:** specialists give
  focused, filtered grounding and an explainable "which source answered" trace; the
  con is more moving parts and an extra orchestration hop (the latency you see in
  Compare). For simple corpora, one agent is fine — that's why the single
  `supply-chain-assistant` is kept as the baseline.
- **Foundry managed agents vs. Copilot Studio (Stop 11):** Foundry keeps everything
  in *your* subscription under *one* identity model (Managed Identity + Entra), with
  full control over instructions, tools, and routing. Copilot Studio trades some of
  that control for a near-zero-code maker experience and Power Platform governance.
  Same index underneath both — show whichever matches the audience.
- **Keyless to Azure, even from a browser:** the page loads anonymously and the
  **Function's** managed identity invokes the agents server-side — the browser never
  holds an Azure credential. The only inbound secret is the Function key in the URL.
- **No extra hosting:** the UI is a static page the existing Function serves — no
  separate web app, no build step. Cheap and self-contained for a POC.

---

## Stop 11 — Capability 1 alt: Copilot Studio (low-code) (~5 min)

> Full steps live in [COPILOT_STUDIO.md](COPILOT_STUDIO.md). Two options — pick **A**
> for a business audience, **B** for a platform audience. **Pre-build this before the
> demo**; don't create it live.

### Option A — Native Azure AI Search knowledge (lowest effort)

**Do (click-by-click):**
1. `https://copilotstudio.microsoft.com` → select your environment.
2. **Create → New agent**, name it *Supply Chain Assistant*, **Create**.
3. **Knowledge → + Add knowledge → Azure AI Search**.
4. Endpoint = `AZURE_SEARCH_ENDPOINT`, index = `supplychain-index`, sign in with an
   account holding **Search Index Data Reader** on the service.
5. Map fields: **Content** = `content`, **Title** = `file_name`, **Citation** =
   `file_name`. Save + enable.
6. **Settings → Generative AI → Generative** orchestration.
7. **Test** with the five sample questions.

### Option B — Custom connector (calls the `/ask` REST API)

**Do:** Import `docs/openapi.yaml` in Power Apps → set Host to the Function hostname,
Base URL `/api`, security = API Key header `x-functions-key`. Add it to the agent as
a **Tool**. (Details in COPILOT_STUDIO.md.)

Same index, completely different build experience. Option A is point-and-click — a
maker wires the index as a knowledge source and Copilot Studio handles retrieval and
citations. Option B routes through *your* API, so the agent inherits the model routing
and the cost reporting. You choose based on how much control vs. how little code you
want.

**Why / trade-offs:**
- **A (native knowledge):** fastest path, fully managed retrieval, automatic
  citations. Less control over chunking, routing, and cost visibility.
- **B (custom connector):** full control and consistent behavior with your other
  channels, but you maintain the API and connector.
- **Governance:** Copilot Studio inherits Power Platform DLP, environment routing,
  and Entra auth — good talking point for centrally-governed customers.

---

## Stop 12 — Wrap: security & cost recap (~2 min)

The two things enterprises always probe:

**Security** — keyless end to end. Managed Identity and Entra RBAC for every hop,
least-privilege roles in one auditable Bicep file, key auth disabled on the data
services. The only inbound secret is the Function key.

**Cost** — Basic Search, scale-to-zero Functions, a cheap default model with selective
escalation, and per-call cost telemetry. See [COST.md](COST.md) for the breakdown.
Everything tears down with one command.

**Do (optional):** Open [COST.md](COST.md).

---

## Stop 13 — Teardown (after the demo, *not* live unless asked)

```pwsh
azd down --purge
```

One command reclaims everything. `--purge` also purges the soft-deleted OpenAI and
Document Intelligence accounts so the subscription is fully clean and the name is freed
for the next deploy.

**Why:** Cognitive Services accounts soft-delete by default and hold their globally
unique subdomain name. `--purge` avoids "name already exists" surprises on the next
`azd up` in the same subscription.

---

## Appendix A — Sample questions (with what each proves)

| Question | Exercises | Routes to |
| --- | --- | --- |
| Which distributor reported a shortage of CoolFlow CF-72? | Unstructured **email** retrieval | cheap |
| How much HydraLube HD-150 is on hand across all systems? | **Cross-ERP** structured aggregation | escalated |
| Summarize the scanned packing slip purchase order for GreaseMax. | **OCR'd PDF** content | cheap |
| Compare sell-in versus sell-out for the APAC region. | **Analytical** multi-source compare | escalated |
| What original units did the SAP S4 inventory use for ThermShield before normalization? | **Normalization audit** trail | cheap |
| Summarize any emails or scanned documents that mention delays, shortages, or quality complaints, and cite the source. | **Unstructured synthesis** + citations | escalated |

## Appendix B — Quick recovery if something breaks on stage

| Symptom | Fix |
| --- | --- |
| First question hangs ~10s | Cold start — you skipped the warm-up. Just wait; it answers. |
| `/api/ask` returns 401 | Re-fetch the key: `$key = az functionapp keys list -g $rg -n $func --query functionKeys.default -o tsv` |
| CLI: "Missing required environment variable" | Run `azd env get-values > .env` in repo root, then `cd api` and retry. |
