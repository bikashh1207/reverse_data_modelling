# Reverse Data Modeling Tool

Reverse-engineers a **Physical**, **Logical**, and **Conceptual** data model from a live
BigQuery dataset plus a business glossary.

The pipeline runs bottom-up, and the split between its stages is deliberate:

| Stage   | How it's produced                            | Why |
| ------- | -------------------------------------------- | --- |
| **PDM** | Deterministic BigQuery schema introspection  | Anything factually derivable from metadata must not be hallucinated |
| **LDM** | Claude (`claude-sonnet-4-6`), given the PDM + glossary | Mapping technical names to business terminology is a judgement task |
| **CDM** | Claude, given the LDM                        | Collapsing entities into domain concepts is a judgement task |

Because the PDM is generated without a model in the loop, the LLM stages only ever
operate on already-verified structure.

---

## Status

| Phase | Scope | State |
| ----- | ----- | ----- |
| 1 | Backend foundation: BigQuery connection, schema introspection, PDM generation, schemas | ✅ Done |
| 2 | Glossary ingestion (CSV/Excel/JSON/manual) | ⏳ Not started |
| 3 | Claude pipeline: LDM + CDM generation with retry | ⏳ Not started |
| 4 | Export: JSON / YAML / Mermaid / PDF / ZIP | ⏳ Not started |
| 5 | React frontend with React Flow diagrams | ⏳ Not started |
| 6 | End-to-end integration testing | ⏳ Not started |

---

## Quick start (backend)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # only needed from phase 3 onward
pytest                        # 96 tests, no credentials required
uvicorn main:app --reload     # http://localhost:8000/docs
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
│   └── bigquery_service.py  All BigQuery I/O
├── routers/                 connection.py, pdm.py
└── tests/                   96 offline tests + recorded schema fixture
```

`inference.py` and `pdm_builder.py` are pure functions over plain dicts with no
`google.cloud` import, which is what makes the entire PDM layer testable offline.

## Tests

96 tests, no credentials and no network. `tests/fixtures/thelook_schema.json` is a
recorded schema modelled on `bigquery-public-data.thelook_ecommerce`, extended with
synthetic tables covering a pure bridge table, a PK-that-is-also-an-FK, a
self-referencing key, and a singular table name ending in `s`.

```bash
cd backend && pytest
```

## API (phase 1)

| Method | Path | Purpose |
| ------ | ---- | ------- |
| `GET`  | `/api/health` | Liveness + whether Claude is configured |
| `POST` | `/api/connect` | Upload a service-account key, open a session |
| `POST` | `/api/disconnect` | Drop credentials, keep generated models |
| `GET`  | `/api/session` | Session state; works without live credentials |
| `GET`  | `/api/projects` | Accessible projects |
| `GET`  | `/api/datasets?project=` | Datasets in a project |
| `GET`  | `/api/tables?project=&dataset=` | Tables with row counts and last-modified |
| `POST` | `/api/pdm/generate` | Introspect and build the PDM |
| `GET`  | `/api/pdm` | Retrieve this session's PDM |

Session id goes in the `X-Session-Id` header (an HttpOnly cookie is set as a fallback).
