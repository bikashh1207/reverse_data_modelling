# Scope: what is built, and what would come next

Two parts. Part A is what ships today, with the caveats stated inline rather than
collected in a footnote. Part B is the road to production use, ordered by what blocks
it rather than by what is interesting.

Legend: ✅ shipped and exercised · ⚠️ shipped with a stated caveat · ❌ not present

---

# Part A — Current capability

## A.1 Connectivity

| Capability | State | Evidence |
| --- | :---: | --- |
| Upload a service-account key, open a session | ✅ | `test_api.py`, `security.py` validation |
| Credential isolation (memory only, redacted logs, never in a response) | ✅ | 14 tests in `test_security.py` |
| List projects, datasets, tables with row counts | ⚠️ | Against a recorded fixture only — see caveat below |
| Upload a `.sql` DDL file, no credentials | ✅ | 21 tests; the supplied credit-risk DDL parses fully |
| Graceful degradation when the service account cannot run query jobs | ✅ | Row counts and declared constraints skipped, not fatal |
| Session survives a backend restart; credentials do not | ✅ | Reported as `credentials_expired`, not a generic 401 |

> ⚠️ **BigQuery introspection has never run against a live warehouse.** The code is
> complete and unit-tested against `tests/fixtures/thelook_schema.json`, a recorded
> schema served through a client double. No GCP credentials were available at any point
> during the build. The `INFORMATION_SCHEMA` queries for declared PK/FK constraints, the
> `__TABLES__` row-count enrichment, and the permission-degradation paths are all
> written to the documented API and tested against that double — but "it works against
> BigQuery" is an inference, not an observation.

## A.2 Physical model generation

| Capability | State | Evidence |
| --- | :---: | --- |
| Read declared `PRIMARY KEY` / `FOREIGN KEY` constraints and prefer them | ✅ | 12 of 13 relationships in the demo are `declared` |
| Infer primary keys by naming convention, declining when ambiguous | ✅ | `test_inference.py` |
| Infer foreign keys with prefix stripping, pluralisation, type-family checks | ✅ | 51 tests including the awkward cases |
| Suppress false positives (`orders.order_id`, denormalised copies, `status`/`address`) | ✅ | Named tests per case |
| Detect self-references (`employees.manager_id`, `customer.group_parent_id`) | ✅ | Hierarchy stem list |
| Detect bridge tables strictly, and emit a derived many-to-many | ✅ | `order_items` correctly stays a first-class entity |
| Flatten nested `RECORD`/`STRUCT` to dotted paths | ✅ | Container kept alongside leaves |
| Every key labelled `declared` / `heuristic` / `profiled` | ✅ | `key_provenance` on every column and relationship |

## A.3 Glossary

| Capability | State | Evidence |
| --- | :---: | --- |
| Ingest CSV, Excel, or JSON; detect column-level vs term-level from headers | ✅ | 29 tests |
| Header alias resolution, with an explicit override | ✅ | `column_mapping` form field |
| Roll a column glossary up into business terms automatically | ✅ | One upload populates both views |
| Manual entry and API push | ✅ | `POST /api/glossary/manual` |
| Curated credit-risk glossary: 189 columns + 8 entities | ✅ | 140 columns carry a regulatory tag; 15 open questions |
| Output matches the warehouse's own `data_glossary` table layout | ✅ | Loads straight back with no mapping step |

## A.4 Logical and conceptual models

| Capability | State | Evidence |
| --- | :---: | --- |
| Deterministic rules engine (business names, logical types, domain grouping) | ✅ | 8 entities → 6 concepts on the demo schema |
| Claude request construction to the specified contract | ⚠️ | Written and unit-tested; never called live — see caveat |
| Retry once on malformed JSON with the specified instruction | ⚠️ | Same |
| Token and latency logging per call | ⚠️ | Same |
| Automatic fallback to rules when no `ANTHROPIC_API_KEY` | ✅ | Every artifact in this repo was produced this way |
| Force a generator explicitly (`?use_claude=true|false`) | ✅ | `routers/models.py` |

> ⚠️ **The Claude path has never executed against the live API.** No API key was
> available. Every LDM and CDM in `artifacts/` came from the deterministic rules engine.
> The system prompt, `max_tokens` values, retry instruction, and logging are implemented
> exactly as specified and covered by unit tests with a stubbed client — but **"Claude
> produces a good logical model for this schema" is an untested claim**, and it is the
> claim a stakeholder is most likely to assume has been proven.
>
> What this means in practice: the *plumbing* is low-risk (a well-documented API, one
> call, one retry). The *output quality* is unknown, which is precisely why the rules
> engine exists as a floor.

## A.5 Data profiling

| Capability | State | Evidence |
| --- | :---: | --- |
| Null count and fraction per column | ✅ | Both profilers |
| Duplicate count per declared primary key | ✅ | Finds all 3 injected duplicates |
| Orphan count per foreign key (anti-join) | ✅ | Finds all 12 + 5 injected orphans |
| Max children per parent (observed cardinality) | ✅ | Reported as a finding |
| Reconcile against the glossary's `is_nullable` | ✅ | Finds all 17 injected nulls |
| Widen-only rule, on nullability and cardinality alike | ✅ | Both directions tested |
| Cost estimate before running | ✅ | `POST /api/profile/estimate` |
| CSV and BigQuery profilers produce identical reports | ✅ | Parity test on the same data |
| Hard spend ceiling | ❌ | Estimate only; nothing stops an expensive run |

## A.6 Visualisation and export

| Capability | State | Evidence |
| --- | :---: | --- |
| Server-rendered SVG matching the supplied reference diagrams | ✅ | Crow's-foot, orthogonal routing, curated columns |
| PNG and PDF via headless Chromium, degrading to 501 when absent | ✅ | Client-side jsPDF fallback in the browser |
| Mermaid `erDiagram` source | ✅ | Per model |
| JSON and YAML, round-trip lossless, key-for-key identical | ✅ | `test_export.py` |
| ZIP bundle: models + diagrams + glossary + profile + manifest | ✅ | 44 KB for the demo |
| Layout beyond ~30 entities | ⚠️ | Curated for 8; large schemas unexercised |

## A.7 Frontend

| Capability | State | Evidence |
| --- | :---: | --- |
| Four pages: Connect, Glossary, Models, Export | ✅ | Walked end to end by `e2e/smoke.mjs` |
| React Flow: dagre layout, crow's-foot markers, minimap, detail sidebar | ✅ | 8 nodes / 13 edges asserted |
| Toggle between interactive and reference-SVG views | ✅ | Both verified in the smoke test |
| Per-step pipeline progress and profiling findings surfaced in the UI | ✅ | 3 errors / 1 warning / 11 notes |
| Session restored on reload | ✅ | Asserted in the smoke test |
| Component unit tests | ❌ | Only the end-to-end walk-through |

## A.8 Quality and operations

| Capability | State | Evidence |
| --- | :---: | --- |
| 272 backend tests, no credentials, no network | ✅ | ~16 seconds |
| Browser end-to-end test | ✅ | `frontend/e2e/smoke.mjs` |
| One-command offline demo | ✅ | `scripts/demo.py`, ~9 s (~1 s without PNG) |
| Deterministic synthetic data with a defect manifest | ✅ | 6,637 rows, fixed seed |
| Authentication / multi-user isolation | ❌ | Session id is a bearer token with no login behind it |
| Audit trail of who generated or edited what | ❌ | — |
| CI pipeline | ❌ | Tests run locally only |
| Containerisation / deployment manifests | ❌ | — |

---

# Part B — To-be scope

Three horizons. Effort bands are S (days), M (weeks), L (months) for one engineer.

## Horizon 1 — required before any real use

Nothing below is optional if this is to point at a production warehouse.

| # | Item | Why it matters | Depends on | Effort |
| --- | --- | --- | --- | :---: |
| 1 | **Run against the live warehouse** and reconcile the result against these fixtures | Every BigQuery claim in Part A is currently an inference. Until it runs against `automated-data-modeling.reverse_data_modelling_poc`, the introspection path is unverified. | **GCP service-account credentials** | S |
| 2 | **Exercise the Claude path end to end**, and compare its LDM/CDM against the rules engine on identical input | The quality of LLM-generated business naming is the central unproven claim. Comparing the two generators on the same PDM makes the difference measurable rather than asserted. | **`ANTHROPIC_API_KEY`** | S |
| 3 | **Authentication and per-user session isolation** | A session id is currently a bearer token with no login behind it. Anyone holding one has that session's models and its BigQuery client. | Identity provider decision (OIDC / internal SSO) | M |
| 4 | **Hard cost ceiling on profiling** | The estimate is advisory. On a warehouse with billion-row tables, one anti-join per foreign key is a bill, not a rounding error. Needs a configurable byte cap enforced before each query, plus `maximum_bytes_billed` on the job. | 1 | S |
| 5 | **CI pipeline** running 272 tests + the browser smoke test on every push | Everything currently passes on one machine. | — | S |
| 6 | **Deployment**: container image, config via environment, health and readiness probes | The tool runs from two terminal windows today. | 3 | M |

## Horizon 2 — what makes it a tool rather than a demo

| # | Item | Why it matters | Depends on | Effort |
| --- | --- | --- | --- | :---: |
| 7 | **Model versioning and diffing** | The question a data team actually asks is "what changed since last week" — a new column, a dropped foreign key, a relationship that stopped holding. Today each run overwrites the last. | Persistent storage per run | M |
| 8 | **Scheduled re-profiling with alerting** | An orphaned foreign key found once is an incident; found every night is a control. Needs a scheduler, a baseline, and a delta notification. | 4, 7 | M |
| 9 | **Human-in-the-loop review of LLM output** | Nothing currently sits between a Claude-proposed entity name and it appearing in an export. A review-and-approve step, with the rules-engine name shown alongside, keeps a human accountable for the business layer. | 2 | M |
| 10 | **Glossary write-back to a catalogue** (Collibra / Alation / Dataplex) | The glossary is currently a CSV in and a CSV out. Real governance means the catalogue is the system of record and this tool proposes changes to it. | Catalogue API access | M |
| 11 | **Layout that scales past ~30 entities** | `chart_views.yaml` is hand-curated for 8. A 200-table warehouse needs domain-level subgraphs, clustering, and drill-down, not a bigger canvas. | — | M |
| 12 | **Postgres instead of SQLite** | SQLite is correct for one process and one user. It is not correct for a shared deployment. | 3, 6 | S |
| 13 | **Editable models in the UI** | A modeller will disagree with an inferred relationship. Today the only recourse is editing exported JSON. | 7 | L |
| 14 | **Frontend component tests** | The smoke test proves the pipeline works; it does not pin component behaviour. | — | S |

## Horizon 3 — where it could go

| # | Item | Why it matters | Depends on | Effort |
| --- | --- | --- | --- | :---: |
| 15 | **Additional warehouse sources** — Snowflake, Databricks, Postgres | The `SchemaSource` protocol already exists and has two implementations. A third is additive: implement `introspect()` and everything downstream is reused unchanged. | — | M each |
| 16 | **Generate dbt models or DDL from an edited logical model** | Closes the loop: reverse-engineer, correct, then forward-engineer. This is what turns a documentation tool into a modelling tool. | 13 | L |
| 17 | **First-class lineage between PDM, LDM, and CDM** | `source_column` and `source_entity` already carry it field by field; exposing it as a queryable graph makes impact analysis possible. | 7 | M |
| 18 | **Regulatory report mapping** — FINREP/COREP fields to the physical columns feeding them | The glossary already tags 140 columns with IFRS 9, Basel III IRB, CRR, AnaCredit, FINREP/COREP. Going from tag to actual report-line mapping is the step that makes this valuable to a regulatory reporting team specifically. | 10 | L |
| 19 | **Semantic diff of business meaning** | Detecting that a column's *definition* changed, not just its type. | 7, 10 | M |

---

## What would change my mind

The profiling layer is the part of this I would most defend, and also the part whose
value is least proven. It found exactly the 4 defect classes that were deliberately
planted in synthetic data — which demonstrates the checks are real, and demonstrates
nothing about the warehouse. Synthetic data cannot reveal what is actually wrong in
production; it can only confirm that the instrument responds.

If Horizon 1 items 1 and 2 come back badly — introspection needing significant rework
against the real `INFORMATION_SCHEMA`, or Claude producing business names no modeller
would accept — then the honest read is that this is a well-tested skeleton rather than a
near-complete product. Both are cheap to find out: each is a day's work once the
credentials exist.
