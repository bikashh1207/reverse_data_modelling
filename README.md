# Reverse Data Modeling Tool

Reverse-engineers a **Physical**, **Logical**, and **Conceptual** data model from a live
BigQuery dataset plus a business glossary.

The pipeline runs bottom-up, and the split between its stages is deliberate:

| Stage   | How it's produced                            | Why |
| ------- | -------------------------------------------- | --- |
| **PDM** | Deterministic schema introspection           | Anything factually derivable from metadata must not be hallucinated |
| **LDM** | Claude (`claude-sonnet-4-6`), given the PDM + glossary | Mapping technical names to business terminology is a judgement task |
| **CDM** | Claude, given the LDM                        | Collapsing entities into domain concepts is a judgement task |

Because the PDM is generated without a model in the loop, the LLM stages only ever
operate on already-verified structure.

Schema comes from **either** a live BigQuery dataset **or** a `.sql` DDL file, and the
LDM/CDM stages fall back to a deterministic rules engine when no `ANTHROPIC_API_KEY` is
set — so the whole pipeline runs with no credentials at all.

## Run the credit-risk demo

```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd .. && python scripts/demo.py
```

On Windows the activation line is `.\.venv\Scripts\Activate.ps1` instead — see
[Windows notes](#windows-notes). Everything else is identical.

No GCP account, no API key, no network. Roughly ten seconds later `artifacts/` holds:

```
credit_risk_pdm.svg / .png / .pdf     physical model
credit_risk_ldm.svg / .png            logical model
credit_risk_cdm.svg / .png            conceptual model
credit_risk_glossary.csv              189 column definitions, 8 entities
{pdm,ldm,cdm}.json / .yaml / .mmd     serialised models + Mermaid source
profile.json                          what the data actually shows
data_models.zip                       everything above, bundled
```

The demo dataset is a retail-banking credit-risk warehouse: `customer`,
`credit_facility`, `credit_exposure`, `collateral`, `collateral_allocation`,
`risk_assessment`, `risk_metric_snapshot`, `credit_event` — 8 entities, 189 columns,
12 declared foreign keys.

---

## Documentation

| Document | For |
| --- | --- |
| [docs/DEMO.md](docs/DEMO.md) | Giving the demo: run-sheet, talking points, anticipated questions, fallbacks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it is built: diagrams, components, design decisions, API, testing |
| [docs/SCOPE.md](docs/SCOPE.md) | What is built and what is not, and the road to production use |

---

## Status

| Phase | Scope | State |
| ----- | ----- | ----- |
| 1 | Backend foundation: BigQuery connection, schema introspection, PDM generation, schemas | ✅ Done |
| 2 | Glossary ingestion (CSV/Excel/JSON/manual) + credit-risk glossary | ✅ Done |
| 3 | LDM + CDM generation — Claude with a deterministic fallback | ✅ Done |
| 4 | DDL source adapter, ER chart rendering (SVG/PNG/PDF/Mermaid) | ✅ Done |
| 5 | Export endpoints (YAML, ZIP, PDF), synthetic demo data, data profiling | ✅ Done |
| 6 | React frontend: four pages, React Flow diagrams, exports | ✅ Done |

---

## Quick start (full stack)

```bash
# backend
cd backend && python -m venv .venv && source .venv/bin/activate
#.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload            # http://localhost:8000/docs

# frontend, in a second shell
cd frontend && npm install
npm run dev                          # http://localhost:5173
```

The frontend proxies `/api` to the backend, so there is nothing else to configure.
Upload `backend/data/ddl/credit_risk.sql` on the Connect page and
`backend/data/glossary/credit_risk_glossary.csv` on the Glossary page to reach a
complete set of models without a GCP account or an API key.

## Quick start (backend)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # only needed to enable Claude
pytest                        # 272 tests, no credentials required
uvicorn main:app --reload     # http://localhost:8000/docs
```

### Connecting to a DDL file (no credentials)

```bash
curl -F "file=@backend/data/ddl/credit_risk.sql" http://localhost:8000/api/connect/ddl
```

### Connecting to BigQuery

```bash
curl -F "file=@/path/to/service-account.json" http://localhost:8000/api/connect
# -> {"session_id": "...", "project_id": "...", ...}

SID=<session_id>
curl -H "X-Session-Id: $SID" "http://localhost:8000/api/datasets?project=bigquery-public-data"
curl -H "X-Session-Id: $SID" "http://localhost:8000/api/tables?project=bigquery-public-data&dataset=thelook_ecommerce"

curl -X POST http://localhost:8000/api/pdm/generate \
     -H "X-Session-Id: $SID" -H "Content-Type: application/json" \
     -d '{"project_id":"bigquery-public-data","dataset_id":"thelook_ecommerce"}'
```

The service account needs `roles/bigquery.metadataViewer` for schema reads. Add
`roles/bigquery.jobUser` **on its own project** to additionally get row counts and
declared PK/FK constraints — without it those enrichments are skipped rather than
failing the request.

---

## Windows notes

Everything runs on Windows; two commands differ, and one default bites.

**Activating the virtualenv.** `source` is a POSIX shell builtin and does not exist
in PowerShell, so `source .venv/bin/activate` fails with
`The term 'source' is not recognized`. Windows puts the scripts under `Scripts\`:

```powershell
.\.venv\Scripts\Activate.ps1     # PowerShell
.venv\Scripts\activate.bat       # cmd.exe
```

If PowerShell refuses with `running scripts is disabled on this system`, allow
locally-created scripts for your user once — this still blocks unsigned downloaded
ones:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

**A bare 500 from every `/api` call in the browser, with nothing in the backend
log.** The Vite proxy target resolves `localhost` to IPv6 `::1` before `127.0.0.1`,
while uvicorn's default bind is IPv4-only. If anything else holds `[::1]:8000` —
WSL's `wslrelay.exe` and Docker Desktop both do — the proxy reaches that instead of
the backend, gets an empty reply, and reports it to the browser as a generic 500.
The traceback you would expect is absent because there was never a backend request.

The proxy target is therefore `127.0.0.1` rather than `localhost`. Check what holds
the port with:

```powershell
Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 8000 |
  Select-Object LocalAddress, OwningProcess
```

`curl.exe http://127.0.0.1:8000/api/health` answering while
`curl.exe http://localhost:8000/api/health` hangs or returns nothing is the
signature of exactly this.

**Logging.** uvicorn's loggers are configured with `propagate: False`, so unhandled
exceptions are printed to the terminal running uvicorn and never reach
`backend/logs/app.log`. Read the console, not the file, when a request 500s.

---

## How the PDM is inferred

**Declared beats inferred, always.** BigQuery supports unenforced `PRIMARY KEY` /
`FOREIGN KEY` constraints, exposed through `INFORMATION_SCHEMA`. Those are read first
and used as-is. Name-matching heuristics only fill the gaps, and every key carries a
`key_provenance` of `declared` or `heuristic` so the UI can show which is which
rather than presenting a guess as ground truth.

**Primary keys**, in descending order of confidence: a declared constraint (composite
supported) → `id` → `<entity>_id` → `<entity>_key` / `_sk` / `_pk` → a single `REQUIRED`
key-shaped column. When two candidates are equally good the key is left empty — a wrong
primary key misdirects every relationship pointing at that table, so declining to guess
is the safer answer.

**Foreign keys** resolve `customer_id` against table names with layer prefixes stripped
(`dim_`, `fact_`, `stg_`, …) and pluralization normalized, then require the two columns'
types to be in the same family. Some cases worth calling out:

- `orders.order_id` is the table's own surrogate key, not a self-reference — suppressed.
- `employees.manager_id` **is** a genuine self-reference — kept.
- `user_profiles.user_id` being both PK and FK implies **one-to-one**, not one-to-many.
- `inventory_items.product_distribution_center_id` is a denormalized copy, not a key.
  It matches no table name and is correctly left alone.
- `status`, `address`, `analysis` end in `s` but are not plurals, and are not stemmed.

**Bridge tables** are flagged only when strict: two or more foreign keys and no business
attributes beyond keys and audit columns. `order_items` carries `sale_price` and
`status` alongside its four foreign keys, so it stays a first-class entity — collapsing
it into a bare many-to-many edge would discard real data. A true bridge table also emits
a derived `many-to-many` relationship *in addition to* its physical one-to-many edges.

**Nested `RECORD`/`STRUCT` fields** are flattened to dotted paths (`address.geo.lat`),
with the container kept alongside its leaves so the nesting stays visible.

---

## Credential handling

The uploaded service-account JSON contains a long-lived RSA private key. Three
independent layers keep it contained:

1. **Memory only.** It is held in a process-local dict, never written to SQLite, and
   evicted on a TTL (default 1 hour) or on `POST /api/disconnect`. It does not survive
   a restart, which is the correct trade — reconnecting costs one file upload.
2. **Never in a response.** No response model has a credential field.
3. **Never in a log.** A redacting filter on the root logger and every handler strips
   PEM blocks (including truncated ones) and sensitive JSON values, so an unhandled
   `google.auth` traceback cannot write key material to disk.

SQLite holds only derived, non-sensitive artifacts: glossary terms and generated
models. So a session's *work* survives a restart while its *credentials* do not — the
API reports that state as `credentials_expired` rather than a generic 401, so the UI
can prompt for a re-upload instead of discarding the session.

Only the read-only BigQuery scope is requested; this tool never writes to the warehouse.

---

## Layout

```
backend/
├── main.py                  FastAPI app, CORS, logging, lifespan
├── config.py                Settings (env / .env)
├── dependencies.py          Session resolution DI
├── security.py              Log redaction + service-account validation
├── models/schemas.py        PDM / LDM / CDM / Glossary Pydantic models
├── services/
│   ├── session_store.py     SQLite artifacts + in-memory credentials
│   ├── inference.py         Pure PK/FK/junction heuristics
│   ├── pdm_builder.py       Inference output -> PDM wire format
│   ├── bigquery_service.py  All BigQuery I/O
│   ├── ddl_parser.py        Tolerant BigQuery CREATE TABLE parser
│   ├── schema_source.py     SchemaSource protocol: BigQuery | DDL
│   ├── glossary_service.py  Ingest, normalise, dedupe, roll up
│   ├── model_rules.py       Deterministic LDM/CDM generation
│   ├── claude_service.py    Claude wrapper: retry, token/latency logging
│   ├── chart_service.py     SVG + Mermaid ER diagrams
│   ├── render_service.py    SVG -> PNG/PDF via headless Chromium
│   ├── export_service.py    JSON/YAML/Mermaid serialisation + ZIP bundles
│   └── profiler.py          DataProfiler protocol: BigQuery | CSV
├── config/
│   ├── chart_views.yaml     Per-entity column subset, colour, layout
│   └── model_rules.yaml     Logical types, relationship phrasing, CDM concepts
├── data/
│   ├── ddl/credit_risk.sql  The warehouse DDL (mojibake repaired)
│   ├── demo/                Generated CSVs + BigQuery schemas (gitignored)
│   └── glossary/            Curated definitions + generated CSV
├── routers/                 connection, glossary, pdm, models, charts, profile, export
└── tests/                   272 offline tests
frontend/
├── src/
│   ├── pages/               ConnectionPage, GlossaryPage, ModelPage, ExportPage
│   ├── components/          ERDiagram (React Flow), EntityNode, GlossaryTable,
│   │                        ModelPanel, ExportPanel, DetailSidebar, FileDrop
│   ├── lib/                 model -> graph normalisation, dagre layout, client PDF
│   ├── services/api.js      Axios client, session header, downloads
│   └── state/               Session and model context
├── e2e/smoke.mjs            Playwright walk-through of all four pages
└── tailwind.config.js
scripts/
├── demo.py                  End-to-end offline pipeline -> artifacts/
├── generate_demo_data.py    Synthetic credit-risk data + bq_load.sh
└── build_glossary.py        Regenerate the glossary CSV from the DDL
```

`inference.py`, `pdm_builder.py`, `model_rules.py` and `chart_service.py` have no
`google.cloud` import, which is what makes the whole modelling layer testable offline.

---

## The credit-risk demo

### What the glossary covers

189 column definitions across 8 entities, in the exact column layout of the
`data_glossary` table in the warehouse DDL, so it can be loaded straight back:

```
table_name, physical_column, data_type, is_nullable, business_entity, business_term,
regulatory_tag, confidence, source_of_definition, definition, open_question
```

140 of 189 columns carry a regulatory tag (IFRS 9, Basel III IRB, CRR, AnaCredit,
FINREP/COREP, PII), and 15 rows raise an **open question** for a data steward. Those
findings are the point of the exercise, not a by-product:

- `collateral.release_date` is typed `STRING` while every other `*_date` is `DATE`.
- All monetary columns are `INT64` — minor units, or lost decimal precision?
- `credit_exposure.collateral_type` duplicates `collateral.collateral_type` with no
  foreign key, so the two will drift.
- `customer.group_parent_id` references `customer_id` but is not declared as a foreign
  key; the connected-client hierarchy it forms drives large-exposure aggregation.

Regenerate after editing `data/glossary/credit_risk_definitions.py`:

```bash
python scripts/build_glossary.py     # fails if any DDL column lacks a definition
```

### Where each fact comes from

| Fact | Source | Why not elsewhere |
| --- | --- | --- |
| Entities, columns, types | DDL | Structural, so it must not be guessed |
| Primary and foreign keys | DDL `NOT ENFORCED` constraints | 12 of 13 relationships are declared |
| `customer.group_parent_id` | Naming heuristic | Not declared; reported as `heuristic` |
| Optionality ("0 to many") | Profile, then glossary `is_nullable` | The DDL declares no `NOT NULL` anywhere |
| Row counts, orphans, duplicates | Data profiling | The constraints are `NOT ENFORCED`, so they are claims |
| Business names, domains | Glossary | Judgement, not derivable from a schema |
| PDM chart column subset | `config/chart_views.yaml` | Legibility is a presentation choice |

### One deviation from the reference

The reference PDM labels `credit_exposure → credit_facility` "1 to many" while
annotating the column `facility_id FK nullable`; the reference LDM labels the same edge
`facility_id (nullable)`. Those disagree. The glossary records the column as nullable
and the PDM chart therefore draws "0 to many". Flip `is_nullable` to `NO` for
`credit_exposure.facility_id` if the mandatory reading is the correct one.

## Data profiling

Every foreign key in the DDL is declared `NOT ENFORCED`: BigQuery accepts the constraint
and then never validates it. So the PDM's "12 declared foreign keys" is a statement of
intent, and whether the rows honour it is a separate question — one that matters here,
since an exposure pointing at a facility that does not exist is a hole in regulatory
reporting rather than a cosmetic defect.

`services/profiler.py` answers it, with two implementations behind one protocol:
`CsvProfiler` (pandas, offline) and `BigQueryProfiler` (aggregate SQL, one pass per table
plus one anti-join per foreign key). It counts nulls per column, duplicates per declared
key, orphans per foreign key, and children per parent.

**Profiling only ever widens a claim, never narrows one.** Observing nulls proves a
column is optional; observing none proves only that this snapshot had none. The same
applies to cardinality: two children under one parent disprove a 1:1 model, while a
snapshot that happens to be 1:1 does not disprove a 1:N one — that observation is
reported as a finding and the model is left alone, so the diagram does not depend on
which day the data was profiled.

Generate the data and run it:

```bash
python scripts/generate_demo_data.py          # ~6,600 rows across 8 tables
python scripts/demo.py                        # now profiles and bundles too
```

The generator plants a known number of defects and records them in `_defects.json`, and
the tests assert the profiler finds exactly those counts. Without that, a passing profile
would be indistinguishable from a check that never ran. Use `--no-inject-defects` for a
clean dataset.

## Tests

272 tests, no credentials and no network. Four suites:

* **Generic inference** against `tests/fixtures/thelook_schema.json`, a recorded schema
  modelled on `bigquery-public-data.thelook_ecommerce` and extended with synthetic
  tables covering a pure bridge table, a PK-that-is-also-an-FK, a self-referencing key,
  and a singular table name ending in `s`.
* **Credit-risk acceptance** (`test_credit_risk_model.py`), where every assertion is tied
  to something visible in the reference ER diagrams — entity list, relationship
  provenance, the curated PDM column subset, `ifrs9_stage` rendering as a category
  rather than a number, and which foreign keys draw as "0 to many".
* **Export** (`test_export.py`), where the substance is round-tripping: every model must
  survive serialise → parse → validate unchanged, in JSON and YAML alike, and the two
  formats must agree key for key.
* **Profiling and generated data** (`test_profiler.py`, `test_demo_data.py`), covering
  the injected-defect counts, the widen-only rule in both directions, the IFRS 9 and
  Basel arithmetic, and a parity check that the CSV and BigQuery profilers produce
  identical reports from identical data.

```bash
cd backend && pytest
```

## Frontend

Four pages, in pipeline order: **Connect** (source upload, project/dataset/table
selection), **Glossary** (upload, manual entry, API status), **Models** (PDM/LDM/CDM
tabs with a progress-tracked "Generate all"), **Export** (per-model preview and
download, plus a ZIP of everything).

Each model is drawn two ways, because neither replaces the other. The **interactive**
view is React Flow with dagre layout, crow's-foot markers, a minimap, and a detail
sidebar carrying the full attribute list and any profiling findings for the selected
entity. The **reference** view is the server-rendered SVG, laid out to match the
supplied reference diagrams — that is the one that goes in a document.

Entity cards deliberately show only the first few attributes. A card showing all
thirty is unreadable at the zoom level where the relationships are visible, and the
full list is one click away.

See `frontend/README.md` for the dev server, the proxy, and the end-to-end test.

## API

| Method | Path | Purpose |
| ------ | ---- | ------- |
| `GET`  | `/api/health` | Liveness + whether Claude is configured |
| `POST` | `/api/connect` | Upload a service-account key, open a session |
| `POST` | `/api/connect/ddl` | Upload a `.sql` file — no credentials needed |
| `POST` | `/api/disconnect` | Drop credentials, keep generated models |
| `GET`  | `/api/session` | Session state; works without live credentials |
| `GET`  | `/api/projects` | Accessible projects |
| `GET`  | `/api/datasets?project=` | Datasets in a project |
| `GET`  | `/api/tables?project=&dataset=` | Tables with row counts and last-modified |
| `POST` | `/api/glossary/upload` | Ingest CSV / Excel / JSON; shape auto-detected |
| `POST` | `/api/glossary/manual` | Add or replace terms from a JSON payload |
| `GET`  | `/api/glossary` | Terms, columns, and open questions; searchable |
| `DELETE` | `/api/glossary/{term}` | Remove one term |
| `POST` | `/api/pdm/generate` | Introspect and build the PDM |
| `POST` | `/api/ldm/generate` | Derive the LDM (`?use_claude=` to force a generator) |
| `POST` | `/api/cdm/generate` | Abstract the CDM |
| `GET`  | `/api/{pdm,ldm,cdm}` | Retrieve a generated model |
| `GET`  | `/api/charts/{model}` | `?format=svg\|png\|pdf\|mermaid` |
| `POST` | `/api/profile/run` | Profile the data behind the PDM |
| `POST` | `/api/profile/estimate` | What that run would scan, without running it |
| `GET`  | `/api/profile` | The stored profile report |
| `GET`  | `/api/export/{model}` | `?format=json\|yaml\|mermaid` |
| `GET`  | `/api/export/all` | ZIP of every model, the glossary, diagrams, and profile |
| `POST` | `/api/export/pdf` | Render frontend-supplied HTML or SVG to PDF |

Session id goes in the `X-Session-Id` header (an HttpOnly cookie is set as a fallback).
