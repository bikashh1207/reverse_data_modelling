# Architecture

Technical reference for the Reverse Data Modeling Tool. For the demo narrative see
[DEMO.md](DEMO.md); for what is and is not built, see [SCOPE.md](SCOPE.md).

---

## 1. System context

```mermaid
graph LR
    User["Data modeller<br/>(browser)"]

    subgraph Client["Frontend — React 18 + Vite"]
        UI["4 pages<br/>Connect · Glossary<br/>Models · Export"]
    end

    subgraph Server["Backend — FastAPI, Python 3.11"]
        API["7 routers<br/>13 services"]
        DB[("SQLite<br/>glossary + models")]
        MEM["In-memory store<br/>credentials only"]
    end

    subgraph Schema["Where structure comes from"]
        DDL["DDL file (.sql)"]
        BQ["BigQuery metadata"]
    end

    subgraph Rows["Where row facts come from"]
        CSV["CSV files on disk"]
        BQR["BigQuery tables"]
    end

    Claude["Anthropic API<br/>claude-sonnet-4-6"]

    User --> UI
    UI -->|"REST + X-Session-Id"| API
    API --> DB
    API --> MEM
    API --> DDL
    API -.-> BQ
    API --> CSV
    API -.-> BQR
    API -.-> Claude

    classDef optional stroke-dasharray: 5 5,fill:#f8fafc
    class BQ,BQR,Claude optional
```

Dashed boxes are optional. Each pair is one Protocol with two implementations — pick
either side and everything downstream is identical.

Both dashed dependencies are genuinely optional. With neither a GCP account nor an
Anthropic key, the tool still produces all three models — schema comes from a DDL file
and the LDM/CDM stages fall back to a deterministic rules engine. That is not a
degraded demo mode bolted on afterwards; it is the configuration every artifact in this
repository was produced under.

---

## 2. Components

```mermaid
graph LR
    subgraph Routers["routers/ — HTTP surface"]
        R1["connection.py"]
        R2["glossary.py"]
        R3["pdm.py"]
        R4["models.py<br/>(ldm + cdm)"]
        R5["profile.py"]
        R6["charts.py"]
        R7["export.py"]
    end

    subgraph Sources["Schema sources"]
        S1["schema_source.py<br/><b>SchemaSource protocol</b>"]
        S2["bigquery_service.py"]
        S3["ddl_parser.py"]
    end

    subgraph Modelling["Modelling — no cloud imports"]
        M1["inference.py<br/>PK/FK/junction heuristics"]
        M2["pdm_builder.py"]
        M3["model_rules.py<br/>deterministic LDM/CDM"]
        M4["claude_service.py"]
    end

    subgraph Data["Data layer"]
        D1["profiler.py<br/><b>DataProfiler protocol</b>"]
        D2["glossary_service.py"]
        D3["session_store.py"]
    end

    subgraph Output["Presentation"]
        O1["chart_service.py<br/>SVG + Mermaid"]
        O2["render_service.py<br/>PNG/PDF"]
        O3["export_service.py<br/>JSON/YAML/ZIP"]
    end

    R1 --> S1
    R3 --> S1
    S1 --> S2
    S1 --> S3
    R3 --> M1 --> M2
    R4 --> M3
    R4 --> M4
    R2 --> D2
    R5 --> D1
    R6 --> O1 --> O2
    R7 --> O3
    R3 --> D3
    R4 --> D3
    R5 --> D3
```

**Exactly one module imports `google.cloud`**: `services/bigquery_service.py`. The other
twelve services — every line of inference, assembly, rules, charting, profiling, and
export — have no cloud dependency at all. That is what makes 272 tests runnable with no
credentials and no network, and it is the constraint that kept the seam honest.

---

## 3. Pipeline

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as FastAPI
    participant S as SchemaSource
    participant L as Claude / rules
    participant P as DataProfiler

    U->>A: POST /api/connect/ddl (or /api/connect)
    A->>S: build source adapter
    A-->>U: session_id

    U->>A: POST /api/glossary/upload
    Note over A: detect shape, normalise, roll up to terms

    U->>A: POST /api/pdm/generate
    A->>S: introspect(project, dataset, tables)
    S-->>A: RawTable[] + DeclaredConstraints
    Note over A: deterministic — declared keys first,<br/>heuristics only fill gaps
    A-->>U: PDM

    U->>A: POST /api/ldm/generate
    A->>L: PDM + glossary
    Note over L: judgement task —<br/>Claude, or rules engine if no key
    L-->>A: LDM
    U->>A: POST /api/cdm/generate
    A->>L: LDM + glossary
    L-->>A: CDM

    U->>A: POST /api/profile/run
    A->>P: profile(PDM)
    Note over P: reads rows, not metadata —<br/>the only stage that does
    P-->>A: ProfileReport + findings
    A-->>U: report, PDM annotated

    U->>A: GET /api/export/all
    A-->>U: ZIP: models + diagrams + glossary + profile
```

The order matters. The PDM is ground truth derived from metadata, so the LLM stages only
ever operate on already-verified structure — they can rename an entity and group it into
a domain, but they cannot invent a table or a column that introspection did not find.

---

## 4. The two abstraction seams

Both are `typing.Protocol`s with two implementations each. They are the reason the tool
demos without a cloud account, and the reason a third warehouse would be an additive
change rather than a rewrite.

### `SchemaSource` — where structure comes from

`backend/services/schema_source.py`

| Implementation | Reads | Cost | Row counts |
| --- | --- | --- | --- |
| `BigQuerySchemaSource` | `INFORMATION_SCHEMA` + table metadata | metadata only, free | yes |
| `DdlSchemaSource` | a parsed `.sql` file | none | `None` — honestly absent |

Both return `(list[RawTable], DeclaredConstraints)` from `introspect()`, so every
downstream stage — inference, assembly, charting — is shared verbatim.

### `DataProfiler` — where row facts come from

`backend/services/profiler.py`

| Implementation | Mechanism | Cost |
| --- | --- | --- |
| `BigQueryProfiler` | one aggregate per table, one anti-join per FK | billed bytes scanned |
| `CsvProfiler` | pandas over CSVs on disk | none |

`test_profiler.py::test_both_profilers_agree_on_the_same_data` runs both against
identical data and asserts the reports match field for field. Two independent code paths
computing the same numbers is only worth having if something checks they agree.

---

## 5. Design decisions

| Decision | Alternative rejected | Why |
| --- | --- | --- |
| Credentials in a process-local dict, never SQLite | Persist the session | A service-account JSON holds a long-lived RSA private key. Writing it to disk turns a short-lived secret into a file that outlives the process and lands in backups. Reconnecting costs one upload. |
| PDM deterministic, LLM only for LDM/CDM | Ask Claude for all three | Anything derivable from metadata must not be hallucinated. Naming and domain grouping are genuine judgement calls; column types are not. |
| Hand-written DDL parser | `sqlglot` | The supplied DDL has unquoted `OPTIONS` values containing commas (`description=Credit events — default, delinquency, ...`). sqlglot truncates them at the first comma. The parser uses a lookahead for `identifier =` to tell an option separator from prose. |
| Pure-Python SVG renderer | Graphviz / Mermaid rendering | The output had to match supplied reference diagrams exactly — orthogonal routing, crow's-foot notation, specific column subsets. Layout engines optimise for their own aesthetics, not for matching a given picture. |
| `chart_views.yaml` curates the chart, not the model | Drop columns from the PDM | The reference diagrams show 8–13 columns per entity; the real tables have up to 33. The PDM keeps every column and the *view* selects. A model that quietly discarded columns to look tidy would be wrong. |
| Rules engine when no API key | Fail without Claude | Makes the absence of a key a degradation rather than a failure, which is what let the whole pipeline be built and tested before any key existed. |
| `WireModel` base overriding `model_dump` | Rename the fields | `schema` shadows a Pydantic attribute and `from` is a Python keyword, so both need aliases. Defaulting `by_alias=True` in one base class means every serialisation path gets the wire format without each call site remembering. |
| Profiling opt-in, separate endpoint | Fold it into PDM generation | It is the only stage that reads rows rather than metadata, so it is the only stage that costs money on BigQuery. `POST /api/profile/estimate` reports the scan before it happens. |

---

## 6. Provenance: the rule that governs the whole model

Every key and relationship carries a `key_provenance` of `declared`, `heuristic`, or
`profiled`, and the precedence is:

> **Declared beats inferred. Profiled beats both — but only in one direction.**

The asymmetry is the important half, and it applies identically to nullability and to
cardinality:

- Observing nulls **proves** a column is optional. Observing none proves only that this
  snapshot had none — it is not a `NOT NULL` constraint.
- Observing two children under one parent **disproves** a 1:1 model. Observing at most
  one child does **not** disprove a 1:N one.

So `apply_profile()` only ever *widens* a claim. The narrowing observation is still
reported, as a finding, where a human can weigh it:

```
INFO  collateral.customer_id: Modelled one-to-many, but no parent has more than one
      child in this snapshot — it behaves as one-to-one. The model is left as declared,
      since the constraint still permits many.
```

Without that rule the diagram would depend on which day the data was profiled.

---

## 7. Data models

`backend/models/schemas.py`. All inherit `WireModel` (aliased serialisation by default).

| Model | Key fields |
| --- | --- |
| `PDM` | `project_id`, `dataset_id`, `entities[]`, `relationships[]` |
| `PDMEntity` | `name`, `schema` (aliased), `columns[]`, `partition_column`, `clustering_fields[]`, `row_count`, `is_junction` |
| `PDMColumn` | `name`, `data_type`, `mode`, `is_primary_key`, `is_foreign_key`, `references`, `key_provenance` |
| `LDM` / `LDMEntity` | business `name`, `domain`, `definition`, `glossary_term`, `source_entity`, `attributes[]` |
| `LDMAttribute` | `name`, `logical_type` (Text/Integer/Decimal/Date/Boolean/Identifier), `required`, `source_column` |
| `CDM` / `CDMConcept` | `name`, `definition`, `domain`, `attributes[]` (names only), `source_entities[]` |
| `CDMRelationship` | `from` (aliased), `to`, `label`, `cardinality` |
| `GlossaryColumnEntry` | 11 fields matching the warehouse's own `data_glossary` table exactly, so output loads straight back |
| `GlossaryTerm` | `term`, `definition`, `synonyms[]`, `source_tables[]`, `domain` |
| `ProfileReport` | `row_counts{}`, `columns[]`, `keys[]`, `relationships[]`, `findings[]` |

`LDMAttribute.source_column` and `LDMEntity.source_entity` preserve PDM→LDM lineage, so
a business name can always be traced back to the physical column it came from.

---

## 8. Security posture

The uploaded service-account JSON contains a long-lived RSA private key. Three
independent layers:

1. **Memory only.** Held in a process-local dict, never written to SQLite, evicted on a
   TTL (default 1 hour) or on `POST /api/disconnect`.
2. **Never in a response.** No response model has a credential field.
3. **Never in a log.** A redacting filter on the root logger *and* every handler strips
   PEM blocks — including truncated ones with no `END` marker — and sensitive JSON
   values, so an unhandled `google.auth` traceback cannot write key material to disk.

SQLite holds only derived, non-sensitive artifacts. A session's *work* therefore
survives a restart while its *credentials* do not; the API reports that as
`credentials_expired` rather than a generic 401 so the UI can prompt for a re-upload
instead of discarding the session.

**Profiling path confinement.** `POST /api/profile/run` accepts a `csv_directory`, which
would otherwise make it a general file-read primitive. `_resolve_csv_directory()`
resolves the path and rejects anything outside `settings.data_dir`.

Only the read-only BigQuery scope is requested. The tool never writes to the warehouse.

---

## 9. API

26 endpoints. Session id goes in the `X-Session-Id` header; an HttpOnly cookie is set as
a fallback.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Liveness, and whether Claude is configured |
| `POST` | `/api/connect` | Upload a service-account key, open a session |
| `POST` | `/api/connect/ddl` | Upload a `.sql` file — no credentials needed |
| `POST` | `/api/disconnect` | Drop credentials, keep generated models |
| `GET` | `/api/session` | Session state; works without live credentials |
| `GET` | `/api/projects` | Accessible projects |
| `GET` | `/api/datasets?project=` | Datasets in a project |
| `GET` | `/api/tables?project=&dataset=` | Tables with row counts and last-modified |
| `POST` | `/api/glossary/upload` | Ingest CSV/Excel/JSON; shape auto-detected |
| `POST` | `/api/glossary/manual` | Add or replace terms from JSON |
| `GET` | `/api/glossary` | Terms, columns, open questions; searchable |
| `DELETE` | `/api/glossary/{term}` | Remove one term |
| `POST` | `/api/pdm/generate` | Introspect and build the PDM |
| `GET` | `/api/pdm` | Retrieve the generated PDM |
| `POST` | `/api/ldm/generate` | Derive the LDM (`?use_claude=` forces a generator) |
| `GET` | `/api/ldm` | Retrieve the generated LDM |
| `POST` | `/api/cdm/generate` | Abstract the CDM |
| `GET` | `/api/cdm` | Retrieve the generated CDM |
| `POST` | `/api/profile/run` | Profile the data behind the PDM |
| `POST` | `/api/profile/estimate` | What that run would scan, without running it |
| `GET` | `/api/profile` | The stored profile report |
| `GET` | `/api/charts/{model}` | `?format=svg\|png\|pdf\|mermaid` |
| `GET` | `/api/charts/{model}/mermaid` | Mermaid `erDiagram` source |
| `GET` | `/api/export/{model}` | `?format=json\|yaml\|mermaid` |
| `GET` | `/api/export/all` | ZIP: models, glossary, diagrams, profile |
| `POST` | `/api/export/pdf` | Render frontend-supplied HTML or SVG to PDF |

---

## 10. Claude integration

`backend/services/claude_service.py`, built to the specified contract:

- Model `claude-sonnet-4-6`; `max_tokens` 8192 for LDM, 4096 for CDM.
- System prompt: *"You are a professional data modeler. Return only valid JSON matching
  the schema provided. No prose, no markdown code fences, no explanation."*
- On a JSON parse failure, one retry with `"Your previous response was not valid JSON.
  Return only the JSON object."` appended.
- Prompt tokens, completion tokens, and latency logged per call to `backend/logs/`.
- A `stop_reason == "max_tokens"` is logged explicitly, since a truncated response
  fails to parse for a reason worth distinguishing from a malformed one.

Structured outputs are not used: assistant prefill returns 400 for this model, so the
system prompt plus parse-and-retry is the working approach.

> **Not yet exercised against the live API.** See [SCOPE.md](SCOPE.md) §A.

---

## 11. Testing

272 tests, no credentials and no network.

| File | Tests | Covers |
| --- | ---: | --- |
| `test_inference.py` | 51 | PK/FK/junction heuristics, plurals, self-references, denormalised copies |
| `test_demo_data.py` | 32 | Referential integrity, IFRS 9 staging, ECL arithmetic, injected-defect counts |
| `test_credit_risk_model.py` | 30 | Acceptance against the supplied reference diagrams |
| `test_glossary_service.py` | 29 | CSV/Excel/JSON ingest, shape detection, aliases, roll-up |
| `test_api_pipeline.py` | 23 | DDL → glossary → models → charts through the API |
| `test_profiler.py` | 22 | Orphans, duplicates, nulls, widen-only rule, CSV/BigQuery parity |
| `test_ddl_parser.py` | 21 | Unquoted options, mojibake repair, metadata-table skipping |
| `test_api.py` | 20 | Connection, session lifecycle, error shapes |
| `test_export.py` | 19 | JSON/YAML round-trips, ZIP contents, PDF endpoint |
| `test_security.py` | 14 | Log redaction, PEM stripping, credential isolation |
| `test_pdm_builder.py` | 11 | Assembly from inference output |

Plus `frontend/e2e/smoke.mjs`, a Playwright walk-through of all four pages that fails on
any console error, failed request, or wrong node/edge count.

**The load-bearing assertion** is in `test_profiler.py`: the generator plants a known
number of defects and records them in `_defects.json`, and the tests assert the profiler
finds *exactly* those counts — 12 orphaned `credit_exposure.facility_id`, 5 orphaned
`collateral_allocation.collateral_id`, 3 duplicate `customer.customer_id`, 17 null
`collateral.market_value`. A check that merely returns a non-empty list looks identical
whether it is counting orphans or counting rows.

---

## 12. Repository layout

```
backend/
├── main.py                  FastAPI app, CORS, logging, lifespan
├── config.py                Settings (env / .env)
├── dependencies.py          Session resolution DI
├── security.py              Log redaction + service-account validation
├── models/schemas.py        All Pydantic models
├── routers/                 connection, glossary, pdm, models, charts, profile, export
├── services/                13 modules; only bigquery_service.py touches google.cloud
├── config/                  chart_views.yaml, model_rules.yaml
├── data/ddl|glossary|demo/  Source DDL, curated glossary, generated CSVs (gitignored)
└── tests/                   272 offline tests
frontend/
├── src/pages/               ConnectionPage, GlossaryPage, ModelPage, ExportPage
├── src/components/          ERDiagram, EntityNode, GlossaryTable, ModelPanel, …
├── src/lib/                 graph normalisation, dagre layout, client-side PDF
├── src/services/api.js      Axios client, session header, downloads
└── e2e/smoke.mjs            Playwright walk-through
scripts/
├── demo.py                  Full offline pipeline → artifacts/
├── generate_demo_data.py    Synthetic credit-risk data + bq_load.sh
└── build_glossary.py        Regenerate the glossary CSV from the DDL
```
