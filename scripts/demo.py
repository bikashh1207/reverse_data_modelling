#!/usr/bin/env python3
"""Run the whole reverse-modelling pipeline offline and write the artefacts.

No GCP account, no Anthropic API key, no network. Parses the credit-risk DDL,
builds the PDM deterministically, ingests the glossary, derives the LDM and
CDM, and renders all three as SVG, PNG and Mermaid.

    python scripts/demo.py

With ANTHROPIC_API_KEY set, the LDM and CDM stages use claude-sonnet-4-6
instead of the rules engine; everything else is unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from config import settings  # noqa: E402
from models.schemas import CDM, LDM, PDM  # noqa: E402
from services import chart_service, claude_service, glossary_service, model_rules  # noqa: E402
from services import render_service  # noqa: E402
from services.ddl_parser import parse_ddl_file  # noqa: E402
from services.pdm_builder import assemble_pdm  # noqa: E402

DEFAULT_DDL = BACKEND / "data" / "ddl" / "credit_risk.sql"
DEFAULT_GLOSSARY = BACKEND / "data" / "glossary" / "credit_risk_glossary.csv"
DEFAULT_OUT = REPO_ROOT / "artifacts"


class Step:
    """Tiny progress reporter, so a slow render does not look like a hang."""

    def __init__(self, index: int, total: int, label: str) -> None:
        self.label = label
        self.prefix = f"[{index}/{total}]"
        self.started = 0.0

    def __enter__(self) -> "Step":
        self.started = time.perf_counter()
        print(f"{self.prefix} {self.label} ... ", end="", flush=True)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        elapsed = (time.perf_counter() - self.started) * 1000
        print("FAILED" if exc_type else f"done ({elapsed:.0f} ms)")
        return False

    @staticmethod
    def detail(text: str) -> None:
        print(f"        {text}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ddl", type=Path, default=DEFAULT_DDL)
    parser.add_argument("--glossary", type=Path, default=DEFAULT_GLOSSARY)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-png", action="store_true", help="Skip rasterising to PNG.")
    args = parser.parse_args()

    for path in (args.ddl, args.glossary):
        if not path.exists():
            print(f"ERROR: {path} not found.", file=sys.stderr)
            return 1

    args.out.mkdir(parents=True, exist_ok=True)
    total = 7 if args.no_png else 8

    print(f"\nReverse Data Modelling — credit risk demo")
    print(f"  DDL      : {args.ddl.relative_to(REPO_ROOT)}")
    print(f"  Glossary : {args.glossary.relative_to(REPO_ROOT)}")
    print(f"  Output   : {args.out.relative_to(REPO_ROOT)}/\n")

    # 1. Parse ---------------------------------------------------------------
    with Step(1, total, "Parsing DDL"):
        parsed = parse_ddl_file(args.ddl)
    Step.detail(f"{len(parsed.tables)} tables, {len(parsed.skipped)} metadata table(s) skipped")
    if parsed.skipped:
        Step.detail(f"skipped: {', '.join(parsed.skipped)}")

    # 2. PDM -----------------------------------------------------------------
    with Step(2, total, "Building physical model"):
        tables = parsed.to_raw_tables()
        declared = parsed.to_declared_constraints()
        pdm = assemble_pdm(
            tables, declared, project_id=parsed.project, dataset_id=parsed.dataset
        )
    declared_count = sum(1 for r in pdm.relationships if r.provenance.value == "declared")
    Step.detail(
        f"{len(pdm.entities)} entities, {len(pdm.relationships)} relationships "
        f"({declared_count} declared, {len(pdm.relationships) - declared_count} inferred)"
    )

    # 3. Glossary ------------------------------------------------------------
    with Step(3, total, "Ingesting glossary"):
        shape, columns, terms, warnings = glossary_service.ingest(
            args.glossary.read_bytes(), args.glossary.name
        )
    Step.detail(f"shape={shape}, {len(columns)} column entries, {len(terms)} business terms")
    open_questions = [c for c in columns if c.open_question]
    Step.detail(f"{len(open_questions)} open questions raised")
    for warning in warnings[:3]:
        Step.detail(f"warning: {warning}")

    # 4. LDM -----------------------------------------------------------------
    use_claude = claude_service.is_configured()
    engine = f"claude ({settings.claude_model})" if use_claude else "rules engine"
    with Step(4, total, f"Deriving logical model via {engine}"):
        if use_claude:
            try:
                ldm = claude_service.generate_ldm(pdm, terms, columns)
            except Exception as exc:  # noqa: BLE001 - demo must always produce output
                print(f"\n        Claude failed ({exc}); falling back to rules.")
                ldm = model_rules.build_ldm(pdm, columns, terms)
        else:
            ldm = model_rules.build_ldm(pdm, columns, terms)
    Step.detail(f"{len(ldm.entities)} entities, {len(ldm.relationships)} relationships")

    # 5. CDM -----------------------------------------------------------------
    with Step(5, total, f"Abstracting conceptual model via {engine}"):
        if use_claude:
            try:
                cdm = claude_service.generate_cdm(ldm, terms)
            except Exception as exc:  # noqa: BLE001
                print(f"\n        Claude failed ({exc}); falling back to rules.")
                cdm = model_rules.build_cdm(ldm, terms)
        else:
            cdm = model_rules.build_cdm(ldm, terms)
    Step.detail(f"{len(cdm.concepts)} concepts, {len(cdm.relationships)} relationships")
    for concept in cdm.concepts:
        Step.detail(f"  {concept.name} <- {', '.join(concept.source_entities)}")

    # 6. Serialize -----------------------------------------------------------
    models: dict[str, PDM | LDM | CDM] = {"pdm": pdm, "ldm": ldm, "cdm": cdm}
    with Step(6, total, "Writing JSON and Mermaid"):
        for name, model in models.items():
            (args.out / f"{name}.json").write_text(
                json.dumps(model.model_dump(mode="json"), indent=2), encoding="utf-8"
            )
            (args.out / f"{name}.mmd").write_text(
                chart_service.to_mermaid(model), encoding="utf-8"
            )
        (args.out / "credit_risk_glossary.csv").write_bytes(args.glossary.read_bytes())

    # 7. SVG -----------------------------------------------------------------
    svgs: dict[str, str] = {}
    with Step(7, total, "Rendering SVG diagrams"):
        for name, model in models.items():
            svg = chart_service.render(model, glossary_columns=columns)
            svgs[name] = svg
            (args.out / f"credit_risk_{name}.svg").write_text(svg, encoding="utf-8")

    # 8. PNG -----------------------------------------------------------------
    if not args.no_png:
        with Step(8, total, "Rasterising to PNG"):
            if render_service.is_available():
                for name, svg in svgs.items():
                    (args.out / f"credit_risk_{name}.png").write_bytes(
                        render_service.svg_to_png(svg)
                    )
                (args.out / "credit_risk_pdm.pdf").write_bytes(
                    render_service.svg_to_pdf(svgs["pdm"])
                )
            else:
                print("skipped ", end="")
                Step.detail("no headless browser found; the SVGs are still complete.")

    print(f"\nArtifacts in {args.out.relative_to(REPO_ROOT)}/:")
    for path in sorted(args.out.iterdir()):
        if path.is_file():
            print(f"  {path.name:<32} {path.stat().st_size:>9,} bytes")

    print("\nCompare credit_risk_pdm.png and credit_risk_ldm.png against the reference diagrams.")
    if not use_claude:
        print(
            "Models were built by the deterministic rules engine. Set ANTHROPIC_API_KEY "
            "to use claude-sonnet-4-6 for the LDM and CDM stages."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
