# Demonstration Guide

This guide gives you everything you need to deliver a smooth, impressive 10-to-20-minute demonstration of the Reverse Data Modeling Tool.

* **Target Time:** 10 minutes for the presentation, plus 10 minutes for Q&A.
* **Technical Details:** See [ARCHITECTURE.md](ARCHITECTURE.md).
* **Scope & Status:** See [SCOPE.md](SCOPE.md).

---

## 1. The Problem (In Simple Terms)

A retail bank has a credit-risk data warehouse containing 8 tables and 189 columns. 

* The **technical database code (DDL)** tells you the column names and data types, but it does **not** explain what those columns mean to the business.
* Nobody remembers what every column represents, which columns matter for government regulations, or whether table relationships actually work in real life.
* Hand-writing documentation and drawing diagrams manually takes weeks.

**What this tool does:** It automatically reads raw database code and builds three clear layers of models:
1. **Physical Data Model (PDM)** — What is in the database.
2. **Logical Data Model (LDM)** — Business-friendly column names and definitions.
3. **Conceptual Data Model (CDM)** — High-level executive view of business concepts.

> 💡 **Key Point to Remember:** This is not just a drawing tool. It is an automated discovery tool that finds the truth about a database that people forgot how to explain.

---

## 2. The Core Concept

The application operates in three simple stages:

| Stage | How It Is Built | Why It Works This Way |
| :--- | :--- | :--- |
| **1. Physical (PDM)** | **100% Exact Rules & Introspection** | Actual facts derived from database code are never guessed or hallucinated by AI. |
| **2. Logical (LDM)** | **AI (Claude) or Smart Rules** + PDM + Glossary | Translating technical names (like `cust_dt_typ`) into business terms ("Customer Type") requires smart judgment. |
| **3. Conceptual (CDM)** | **AI (Claude) or Smart Rules** + LDM | Grouping related tables into big business concepts requires high-level judgment. |

Because Stage 1 (PDM) is built with 100% factual rules, **the AI only works with verified facts**. The AI can rename tables and group concepts, but it can **never** invent fake tables or columns.

### The Golden Rule of Data Trust:
> **Declared constraints beat inferred guesses. Real profiled data beats both — but only to prove broken data.**

* **Declared**: Explicit rules written in SQL code.
* **Inferred / Heuristic**: Smart guesses based on column names.
* **Profiled**: Real row checks on actual data.

---

## 3. Pre-Demo Setup Checklist

Complete these steps **before** starting your presentation!

### Step A: Start the Applications

Open your terminal and run:

```bash
# 1. Generate the demo data (Required after a fresh git clone)
python scripts/generate_demo_data.py

# 2. Start Backend Service
cd backend
source .venv/bin/activate        # On Windows: .\.venv\Scripts\Activate.ps1
uvicorn main:app --reload        # Runs on http://localhost:8000

# 3. Start Frontend UI (In a second terminal)
cd frontend
npm install
npm run dev                      # Runs on http://localhost:5173
```

*(Windows users: If `source` gives an error, use `.\.venv\Scripts\Activate.ps1`. See [Windows Notes](../README.md#windows-notes)).*

### Step B: Verification Checklist
- [ ] Open `http://localhost:5173` in your browser.
- [ ] Clear browser cache/local storage so you start with a clean session.
- [ ] Check `http://127.0.0.1:8000/api/health` in a browser tab to confirm it returns `{"status":"ok"}`.
- [ ] Make sure you know where these 2 demo files are located on your computer:
  * `backend/data/ddl/credit_risk.sql` (Database structure file)
  * `backend/data/glossary/credit_risk_glossary.csv` (Business glossary file)
- [ ] Close unnecessary browser tabs so the visual diagram has maximum screen space.

---

## 4. The 10-Minute Presentation Script (Beat by Beat)

### Beat 1 — Connecting to the Data (1 Minute)

* **What to do:** Go to the **Connect** page $\rightarrow$ Select **DDL file** $\rightarrow$ Upload `backend/data/ddl/credit_risk.sql`.
* **What to say:** 
  > *"I am connecting using a local SQL file instead of cloud passwords. No cloud account is required, no query fees are spent, and no data leaves this laptop. The exact same process works with Google BigQuery!"*
* **What to see:** A green badge `automated-data-modeling` and a list showing **8 tables**.
* **Pro Tip:** Point out that `data_glossary` is skipped automatically because the system recognizes it as a metadata helper table, not a business table.

![Connect Page](images/01-connect.png)

---

### Beat 2 — Uploading the Business Glossary (2 Minutes)

* **What to do:** Go to the **Glossary** page $\rightarrow$ Upload `credit_risk_glossary.csv` $\rightarrow$ Click the **Columns** tab.
* **What to say:** 
  > *"The glossary provides what raw database code cannot: business definitions, regulatory tags, and mandatory rules. Uploading one file automatically builds both term definitions and column-level details."*
* **What to see:** Message showing: `Ingested as a column glossary: 197 rows read, 8 terms and 197 column entries stored`.
* **Click "Open Questions":** 
  > *"Notice these 15 open questions! The tool highlights data inconsistencies automatically — like date columns stored as text, or missing decimal formatting. Finding these questions is one of the main values of this tool."*

![Glossary Page](images/02-glossary.png)

---

### Beat 3 — Generating the Physical Model (1 Minute)

* **What to do:** Return to **Connect** page $\rightarrow$ Click **Introspect schema**.
* **What to say:** 
  > *"This step is 100% deterministic and factual. No AI model is guessing here. Every table and connection comes straight from the database code."*
* **What to see:** The **Models** page opens with the Physical Data Model (PDM) showing **8 entities and 13 relationships**.
* **Pro Tip:** Mention that 12 relationships were explicitly declared in code, and 1 self-referential relationship (`group_parent_id`) was smartly inferred by name matching.

---

### Beat 4 — Generating Logical & Conceptual Models (2 Minutes)

* **What to do:** Click the **Generate all models** button.
* **What to say:** 
  > *"Now that our Physical Model is verified, the system builds the Logical and Conceptual business models, then scans the actual rows."*
* **What to see:** 
  * Switch to **LDM tab:** Technical column names become friendly business names (e.g. `Text`, `Identifier`, `Decimal`, `Date`).
  * Switch to **CDM tab:** 8 physical tables collapse into **6 clear business concepts** (e.g., `COLLATERAL` and `COLLATERAL_ALLOCATION` become one *Collateral* concept).

![Logical Model](images/03-models-ldm.png)

---

### Beat 5 — Data Profiling & Finding Defects (3 Minutes) ⭐ *Most Important Step!*

* **What to do:** Stay on the **Models** page (PDM tab). Look at the **Profile Findings Bar**.
* **What to say:** 
  > *"Here is where this tool shines above simple drawing software. In BigQuery, foreign keys are NOT ENFORCED by default. The database accepts relationship rules but never checks if rows actually follow them. Our tool profiles the real rows to verify if relationships hold true!"*
* **What to see:** `Profiled 6,637 rows` $\cdot$ **3 Errors** $\cdot$ **1 Warning** $\cdot$ 11 Notes.
* **Highlight the Errors:**
  1. `credit_exposure.facility_id`: 12 rows point to a facility ID that does not exist! (Orphan records)
  2. `collateral_allocation.collateral_id`: 5 rows reference non-existent collateral!
  3. `customer.customer_id`: 3 duplicate primary keys found!
  4. `collateral.market_value` (Warning): 17 rows are blank/null, even though the glossary lists market value as mandatory.

![Physical Model Profiling](images/04-models-pdm.png)

---

### Beat 6 — Exporting & Diagram Views (1 Minute)

* **What to do:** Toggle between **Interactive** and **Reference** view on the diagram, then visit the **Export** page.
* **What to say:** 
  > *"You get two diagram views: Interactive React Flow for exploring, and publication-ready SVG for official documentation. You can export everything as JSON, YAML, SVG, or a single ZIP package!"*

![Export Page](images/06-export.png)

---

## 5. Summary: 5 Core Talking Points

If your audience remembers only 5 key points, make sure it is these:

1. **The Physical Model is 100% Factual:** Built without AI guessing, with clear provenance tags for every key.
2. **Validates Unenforced Constraints:** Found 17 broken/orphaned links across 6,637 rows that BigQuery ignored.
3. **Data Profiling Rule:** Nulls prove optionality; missing nulls do not prove a constraint.
4. **Highlights Open Questions:** Raised 15 business data questions for humans to review.
5. **Runs Fully Offline & Free:** Works in seconds without any cloud credentials or paid AI keys.

---

## 6. Frequently Asked Questions (Q&A Preparation)

* **Q: Can the AI hallucinate fake tables or columns?**
  * *Answer:* No! The AI only operates on already-verified Physical structures. It can only rename or group items into business concepts.
* **Q: Does running this tool cost money?**
  * *Answer:* Schema reading and model generation are metadata-only and 100% free. Data profiling reads rows, but the app provides a cost estimate beforehand.
* **Q: What if our team doesn't have a business glossary file?**
  * *Answer:* The tool still works! It will display technical names in the Logical layer and notify you that glossary definitions are unattached.
* **Q: How does this differ from a Data Catalog?**
  * *Answer:* A catalog stores what people *tell* it. This tool discovers what is *actually inside* your database and highlights differences.

---

## 7. Troubleshooting (If Anything Goes Wrong During the Demo)

1. **If the Web UI won't open or backend fails:**
   * Open your terminal and run:
     ```bash
     python scripts/demo.py --no-png
     ```
   * This command runs the entire pipeline in 1 second and prints all facts, stats, open questions, and profiling errors directly to your screen!
2. **If a single page has a visual glitch:**
   * Open pre-generated output images inside the `artifacts/` folder (`credit_risk_pdm.png`, `credit_risk_ldm.png`, `credit_risk_cdm.png`).
3. **If internet drops:**
   * Everything runs 100% offline locally — no internet required!

---

## 8. Quick Numbers Reference Cheat Sheet

| Metric | Count |
| :--- | :---: |
| Database tables present / modeled | 9 / **8** (`data_glossary` skipped) |
| Total entities / relationships | 8 / **13** |
| Declared / Inferred relationships | **12 / 1** |
| Glossary entries / terms | **189 / 8** |
| Regulatory tagged columns | **140** |
| Open questions generated | **15** |
| Conceptual business concepts | **6** |
| Profiled data rows | **6,637** |
| Data profile findings | **3 errors, 1 warning, 11 notes** |
| Full offline pipeline speed | **~1 second** |
