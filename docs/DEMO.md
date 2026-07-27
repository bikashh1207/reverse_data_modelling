# Demo guide

Everything needed to give this demo, including what to say and what to do when it
breaks. Technical detail lives in [ARCHITECTURE.md](ARCHITECTURE.md); what is and is not
built lives in [SCOPE.md](SCOPE.md).

**Budget:** 10 minutes live, 20 with questions.

---

## 1. The problem, in one paragraph

A retail-banking credit-risk warehouse has 8 tables and 189 columns. Its *physical*
structure is documented — you can read the DDL. What those columns **mean** to the
business, which of them a regulator would care about, and whether the relationships the
schema declares actually **hold in the data** are all undocumented. Reverse data
modelling recovers the missing layers: a Logical model in business language and a
Conceptual model a non-technical stakeholder can read, both derived from the physical
schema rather than written from scratch.

The distinction worth landing early: this is not a diagramming tool. It is a tool for
finding out what is true about a warehouse nobody fully remembers building.

---

## 2. The idea the whole demo rests on

The pipeline splits into three stages, and **the split is the design**:

| Stage | How it is produced | Why |
| --- | --- | --- |
| **PDM** — Physical | Deterministic schema introspection | Anything factually derivable from metadata must never be hallucinated |
| **LDM** — Logical | Claude (`claude-sonnet-4-6`), given the PDM + glossary | Mapping `cust_dt_typ` to "Customer Type" is a judgement task |
| **CDM** — Conceptual | Claude, given the LDM | Collapsing entities into domain concepts is a judgement task |

Because the PDM is generated with no model in the loop, **the LLM only ever operates on
already-verified structure**. It can rename an entity, group it into a domain, and
phrase a relationship in business terms. It cannot invent a table or a column that
introspection did not find.

Layered on top is one rule that governs every claim the tool makes:

> **Declared beats inferred. Profiled beats both — but only in one direction.**

Every key carries a provenance of `declared`, `heuristic`, or `profiled`, and the UI
shows which is which. A guess never gets presented as a fact.

---

## 3. Pre-flight checklist

Do all of this **before** the room fills up.

```bash
# 1. Generate the demo data (CSVs are gitignored — this is required after a fresh clone)
python scripts/generate_demo_data.py

# 2. Backend
cd backend && source .venv/bin/activate && uvicorn main:app --reload    # :8000

# 3. Frontend, second terminal
cd frontend && npm install && npm run dev                               # :5173
```

On Windows, activate with `.\.venv\Scripts\Activate.ps1` — `source` does not exist in
PowerShell. See [Windows notes](../README.md#windows-notes).

Then:

- [ ] Open `http://localhost:5173` and **clear localStorage** so the session starts empty
      (DevTools → Application → Local Storage → delete `rdm.session_id`)
- [ ] Confirm `http://127.0.0.1:8000/api/health` returns `{"status":"ok"}` — use
      `127.0.0.1`, not `localhost`, so the check exercises the same address the dev
      proxy uses rather than an IPv6 listener that may not be the backend
- [ ] Have `backend/data/ddl/credit_risk.sql` and
      `backend/data/glossary/credit_risk_glossary.csv` findable in the file dialog
- [ ] Confirm `artifacts/` is populated — that is the fallback
- [ ] Close other tabs; the diagram needs the screen width

**Two files you will upload.** Know where they are without hunting:

```
backend/data/ddl/credit_risk.sql                    ← step 1
backend/data/glossary/credit_risk_glossary.csv      ← step 2
```

---

## 4. Run-sheet — the 10-minute demo

Six beats. The **Say** column is the point; the **See** column is what to check actually
appeared before moving on.

### Beat 1 — Connect (1 min)

| | |
| --- | --- |
| **Do** | Connect page → *DDL file* → upload `backend/data/ddl/credit_risk.sql` |
| **Say** | "I'm connecting with a DDL file rather than credentials. No GCP account, no query cost, nothing leaves this laptop. The same code path takes a service-account key and reads BigQuery directly — it's one protocol with two implementations." |
| **See** | Green badge `automated-data-modeling`. Table list showing **8 tables**. |

Point out: **`data_glossary` is not in the list.** The DDL contains 9 `CREATE TABLE`
statements; the parser recognises `data_glossary` as a metadata table and skips it. You
do not want your glossary table modelled as a business entity.

> Takes ~2 seconds for the table list to populate — project, dataset and tables are three
> sequential calls. Don't click ahead.

![Connect page](images/01-connect.png)

### Beat 2 — Glossary (2 min)

| | |
| --- | --- |
| **Do** | Glossary page → upload `credit_risk_glossary.csv` → click the **Columns** tab |
| **Say** | "The glossary is what a schema can't tell you: business meaning, domain, and which columns are genuinely mandatory. This one is column-level; the tool detected that from the headers and rolled it up into business terms automatically, so one upload populates both views." |
| **See** | `Ingested as a column glossary: 197 rows read, 8 terms and 197 column entries stored` |

Then click **Open questions** — and slow down, because this is the most interesting
thing on the screen:

> **15 open questions.** The glossary doesn't just define columns, it records what
> couldn't be determined. For example: `collateral.release_date` is typed `STRING` while
> every other date column in the warehouse is `DATE`. And every monetary column is
> `INT64` — either minor units by convention, or decimal precision was lost. A data
> steward has to answer those. **The questions are the product, not a by-product.**

Worth quoting: **140 of the 189 columns carry a regulatory tag** — IFRS 9, Basel III
IRB, CRR, AnaCredit, FINREP/COREP, PII.

![Glossary page](images/02-glossary.png)

### Beat 3 — Introspect (1 min)

| | |
| --- | --- |
| **Do** | Back to Connect → **Introspect schema** |
| **Say** | "This step is completely deterministic. No language model is involved. Whatever comes out, I can point at the line of DDL it came from." |
| **See** | Lands on the Models page with the PDM drawn: **8 entities, 13 relationships** |

The number to quote: **12 of the 13 relationships are `declared`** — read from the DDL's
own `FOREIGN KEY` constraints. Exactly one, `customer.group_parent_id`, is
`heuristic` — inferred from the naming convention, because a customer belonging to a
parent group is a self-reference the DDL never declares. Click that entity and show the
sidebar labelling it as inferred.

### Beat 4 — Generate all models (2 min)

| | |
| --- | --- |
| **Do** | **Generate all models** |
| **Say** | "PDM is done, so this runs the logical and conceptual stages, then profiles the data." |
| **See** | Per-step progress: PDM ● LDM ● CDM ● PROFILE ● |

Switch to the **LDM** tab: physical names have become business names, types have been
abstracted to logical ones (Text, Identifier, Decimal, Date), and entities carry domains
and definitions from the glossary.

![Logical model](images/03-models-ldm.png)

Switch to **CDM**: **8 entities collapsed into 6 concepts.** `COLLATERAL` and
`COLLATERAL_ALLOCATION` became one *Collateral* concept; `RISK_ASSESSMENT` and
`RISK_METRIC_SNAPSHOT` became *Risk Measurement*. No types, no keys — just business
concepts and how they relate.

> **Say this out loud:** "There's no Anthropic API key configured here, so that ran on
> the deterministic rules engine — you can see it in the header. With a key, those two
> stages go to Claude instead. The fallback isn't a demo mode; it means no key is a
> degradation rather than a failure."
>
> Being straight about this is better than being caught by it. See
> [SCOPE.md §A.4](SCOPE.md#a4-logical-and-conceptual-models).

### Beat 5 — Profiling findings (3 min) — **the important one**

| | |
| --- | --- |
| **Do** | Stay on the Models page, PDM tab. Point at the findings bar. |
| **Say** | "Here's where it stops being a documentation tool." |
| **See** | `Profiled 6,637 rows` · **3 errors** · **1 warning** · 11 notes |

The setup, then the payoff:

> "Every foreign key in this warehouse is declared `NOT ENFORCED`. That's not sloppiness
> — BigQuery has no other option; it accepts the constraint and then never validates it.
> So the '12 declared foreign keys' I showed you earlier are a statement of **intent**.
> Whether the rows honour it is a completely separate question."

Then read the errors out:

```
ERROR  credit_exposure.facility_id — 12 of 935 rows reference a credit_facility
       that does not exist
ERROR  collateral_allocation.collateral_id — 5 of 415 rows reference a collateral
       that does not exist
ERROR  customer.customer_id — 3 duplicate primary key values across 503 rows
WARN   collateral.market_value — glossary marks this mandatory, but 17 rows (4.5%)
       are null
```

> "In a credit-risk warehouse, an exposure pointing at a facility that doesn't exist
> isn't a cosmetic defect. It's a hole in regulatory reporting."

Click `credit_exposure` and show the findings in the detail sidebar, attached to the
entity.

![Physical model with profiling findings](images/04-models-pdm.png)

**If someone asks how you know the profiler works** — and they should — this is the best
answer in the demo:

> "The synthetic data generator plants a known number of defects and writes them to a
> manifest. The test suite asserts the profiler finds *exactly* those counts: 12, 5, 3,
> and 17. A check that returns a non-empty list looks identical whether it's counting
> orphans or counting rows. Matching the count is what makes it a real check."

### Beat 6 — Export (1 min)

| | |
| --- | --- |
| **Do** | Toggle **Reference** on the diagram, then go to the Export page |
| **Say** | "Two views of the same model, because neither replaces the other." |

- **Interactive** — React Flow: pan, zoom, click an entity for its full attribute list.
- **Reference** — server-rendered SVG, laid out to match the reference diagrams that
  were supplied. That's the one that goes in a document.

![Reference SVG view](images/05-reference-svg.png)

On Export: switch a panel from JSON to **YAML** to show they are key-for-key identical,
then **Download all (ZIP)** — three models, an SVG per model, the glossary CSV, the
profile report, and a manifest.

![Export page](images/06-export.png)

---

## 5. The five points to land

If the room remembers only five things:

1. **The PDM is not generated by an LLM.** Deterministic introspection, with declared
   constraints preferred over heuristics and every key labelled with which it was.
2. **Every foreign key here is `NOT ENFORCED`**, so the schema's relationships are
   claims until something checks them. This tool checks them: 17 orphaned references in
   6,637 rows.
3. **Profiling only ever widens a claim.** Nulls prove a column is optional; *no* nulls
   prove nothing at all. Same for cardinality. Otherwise the diagram would depend on
   which day you profiled.
4. **The glossary raised 15 questions a human has to answer.** A tool that produced a
   confident answer for all 189 columns would be less useful, not more.
5. **It runs with no cloud account and no API key** — in about a second, offline. That
   is a design property, not a demo trick: it is what made the whole thing testable.

---

## 6. Questions you should expect

**"Does the LLM make things up?"**
It can't invent structure — it never sees the warehouse, only a PDM that was derived
deterministically. What it *can* get wrong is a business name or a domain grouping,
which is why the rules engine exists as a floor and why Horizon 2 adds a human approval
step. And the honest part: the Claude path has not yet been run against the live API
(SCOPE.md §A.4).

**"What does it cost to run?"**
Everything except profiling is metadata-only and free. Profiling reads rows: one
aggregate per table plus one anti-join per foreign key. `POST /api/profile/estimate`
reports the upper bound before you commit to it. There is not yet a hard spend ceiling —
that's Horizon 1 item 4.

**"Can we point it at production tomorrow?"**
Technically the code path exists and is unit-tested. Honestly: it has never run against
a live BigQuery warehouse, because no credentials were available. That's a day's work to
verify, and it is the first item in Horizon 1. Before *production* production you'd also
want authentication (item 3), a cost ceiling (item 4), and CI (item 5).

**"What happens with 500 tables?"**
Introspection is capped at 200 tables per run and does one metadata round-trip per
table, so it scales linearly and fine. The *diagram* does not — layout is curated for 8
entities and would need domain-level subgraphs and drill-down. That's Horizon 2 item 11,
and I'd call it unexercised rather than solved.

**"What if we don't have a glossary?"**
It still runs. The LDM carries physical names and no business definitions, and the UI
warns you. The glossary is what turns a renaming exercise into a business model — but
the tool degrades rather than refusing.

**"How is this different from a data catalogue?"**
A catalogue stores what someone told it. This derives what is actually there, and tells
you where the two disagree. They're complementary — writing the result back to a
catalogue is Horizon 2 item 10.

**"Why does the exposure-to-facility line look different from our reference diagram?"**
Deliberate, and worth owning. The reference PDM labels that relationship "1 to many"
while annotating the column `facility_id FK nullable`; the reference LDM labels it
`facility_id (nullable)`. Those two disagree with each other. The glossary records the
column as nullable, so the chart draws "0 to many". Flip `is_nullable` to `NO` for
`credit_exposure.facility_id` if the mandatory reading is the correct one — it is a
one-line change, and it is exactly the kind of question the tool exists to surface.

---

## 7. If it breaks

**Escalating fallbacks, fastest first.**

1. **Frontend won't load / backend down** — run the whole pipeline in a terminal:

   ```bash
   python scripts/demo.py --no-png     # ~1 second
   ```

   It prints every number in this document: 8 tables, 13 relationships, 197 glossary
   rows, 15 open questions, 6,637 profiled rows, and the four findings. It is arguably a
   *better* demo of the profiling section than the UI, because the findings are the
   whole output.

2. **A single page misbehaves** — the artifacts are already on disk from a previous run.
   Open `artifacts/credit_risk_pdm.png`, `credit_risk_ldm.png`, `credit_risk_cdm.png`
   and `profile.json` directly.

3. **Nothing works at all** — the screenshots in [`images/`](images/) show all four
   pages. Talk over those.

4. **Asked something you don't know** — say so, and point at
   [SCOPE.md](SCOPE.md). The two things genuinely unverified are named there explicitly;
   being the person who already knew that is a much better position than being the
   person who is told.

---

## 8. Numbers cheat-sheet

Every figure here comes from `python scripts/demo.py`, run against the committed DDL,
glossary, and generated data.

| | |
| --- | ---: |
| Tables in the DDL / modelled | 9 / **8** (`data_glossary` skipped) |
| Entities / relationships | 8 / **13** |
| Declared / heuristic relationships | **12 / 1** |
| Glossary column entries / business terms | **189 / 8** |
| Columns with a regulatory tag | **140** |
| Open questions raised | **15** |
| CDM concepts | **6** |
| Rows profiled | **6,637** |
| Findings | 3 errors, 1 warning, 11 notes |
| Backend tests | **272**, ~16 s, no network |
| Full offline pipeline | ~1 s (~9 s with PNG rasterising) |
