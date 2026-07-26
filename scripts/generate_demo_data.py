#!/usr/bin/env python3
"""Generate synthetic retail-banking credit-risk data.

Two properties matter more than volume:

**The numbers hang together.** IFRS 9 stage follows from arrears and SICR rather
than a random draw; ECL is PD x LGD x EAD over the horizon the stage requires;
LGD falls as collateral coverage rises; a defaulted customer has a matching
credit event. Data where those relationships are noise looks plausible in a
spreadsheet and falls apart the moment anyone queries it.

**The defects are deliberate and counted.** Orphaned foreign keys, duplicate
primary keys, and nulls in columns the glossary calls mandatory are injected on
purpose, and the exact counts are written to ``_defects.json``. Without them the
profiler always returns a clean bill of health and nobody can tell whether it
actually works; with the manifest, the tests can assert that the profiler finds
precisely what was planted.

Column order and types come from the parsed DDL, so the CSVs load into the real
tables without a mapping step.

    python scripts/generate_demo_data.py --scale small
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from services.ddl_parser import ParsedTable, parse_ddl_file  # noqa: E402

SEED = 20260726
REPORTING_DATES = [date(2025, 10, 31), date(2025, 11, 30), date(2025, 12, 31)]
AS_OF = REPORTING_DATES[-1]

SCALES = {"small": 500, "medium": 2_500, "large": 10_000}

# Internal masterscale: grade -> through-the-cycle one-year PD.
MASTERSCALE: list[tuple[str, float]] = [
    ("AAA", 0.0002), ("AA", 0.0005), ("A", 0.0012), ("BBB+", 0.0025),
    ("BBB", 0.0048), ("BBB-", 0.0090), ("BB+", 0.0160), ("BB", 0.0280),
    ("BB-", 0.0450), ("B+", 0.0720), ("B", 0.1100), ("B-", 0.1650),
    ("CCC", 0.2400), ("D", 1.0000),
]
# Weighted toward investment grade, as a real retail book is.
GRADE_WEIGHTS = [2, 4, 8, 12, 16, 15, 12, 10, 8, 5, 4, 2, 1, 1]

CUSTOMER_TYPES = [("RETAIL", 0.72), ("SME", 0.20), ("CORPORATE", 0.08)]
SEGMENTS = {
    "RETAIL": ["Mass Retail", "Affluent", "Private Banking"],
    "SME": ["Small Business", "Mid Corporate"],
    "CORPORATE": ["Large Corporate", "Institutional"],
}
COUNTRIES = [("GB", 0.62), ("IE", 0.11), ("FR", 0.09), ("DE", 0.08), ("NL", 0.05), ("ES", 0.05)]
INDUSTRIES = [
    ("62010", "Computer programming activities"),
    ("41201", "Construction of commercial buildings"),
    ("47110", "Retail sale in non-specialised stores"),
    ("68209", "Letting of own or leased real estate"),
    ("86101", "Hospital activities"),
    ("49410", "Freight transport by road"),
    ("10710", "Manufacture of bread and fresh pastry"),
    ("70229", "Management consultancy activities"),
]

FACILITY_TYPES = [
    # (type, sub-product, committed, credit conversion factor)
    ("Term Loan", "Amortising Term Loan", True, 1.00),
    ("Revolving Credit", "RCF", True, 0.50),
    ("Overdraft", "Business Overdraft", False, 0.20),
    ("Mortgage", "Residential Mortgage", True, 1.00),
    ("Credit Card", "Consumer Card", False, 0.20),
    ("Guarantee", "Performance Guarantee", True, 0.50),
]

PRODUCTS = {
    "Mortgage": ("Residential Mortgage", "Retail Residential Mortgage", "Residential Property"),
    "Term Loan": ("Business Term Loan", "Corporate", "Commercial Property"),
    "Revolving Credit": ("Revolving Facility", "Corporate", "Financial Collateral"),
    "Overdraft": ("Business Overdraft", "Qualifying Revolving Retail", "Cash Deposit"),
    "Credit Card": ("Consumer Credit Card", "Qualifying Revolving Retail", "Unsecured"),
    "Guarantee": ("Performance Guarantee", "Corporate", "Cash Deposit"),
}

COLLATERAL_TYPES = [
    # (type, sub-type, Basel class, eligible, regulatory haircut)
    ("Residential Property", "Owner Occupied", "Immovable Property", True, 0.00),
    ("Commercial Property", "Office", "Immovable Property", True, 0.00),
    ("Cash Deposit", "Term Deposit", "Financial Collateral", True, 0.00),
    ("Financial Instrument", "Listed Equity", "Financial Collateral", True, 0.25),
    ("Financial Instrument", "Sovereign Bond", "Financial Collateral", True, 0.04),
    ("Guarantee", "Parent Guarantee", "Unfunded Protection", True, 0.00),
    ("Plant and Machinery", "Manufacturing Equipment", "Other Physical", False, 0.40),
]

EVENT_TYPES = ["Delinquency", "Default", "Restructuring", "Watchlist Entry", "Cure"]
SOURCE_SYSTEMS = ["CORE_BANKING", "LOAN_ORIGINATION", "COLLATERAL_MGT", "RISK_ENGINE"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def weighted(rng: random.Random, options: list[tuple[Any, float]]) -> Any:
    return rng.choices([o for o, _ in options], weights=[w for _, w in options], k=1)[0]


def cumulative_pd(one_year_pd: float, years: float) -> float:
    """Cumulative PD over ``years``, compounded from a marginal annual PD."""
    years = max(0.0, min(years, 30.0))
    return min(0.999, 1.0 - (1.0 - one_year_pd) ** years)


def ecl_pair(one_year_pd: float, lgd: float, ead: int, maturity_years: float) -> tuple[int, int]:
    """Return ``(ecl_12m, ecl_lifetime)`` with the IFRS 9 relationship intact.

    Twelve-month ECL is the portion of lifetime ECL arising from defaults
    possible in the next twelve months, so it can never exceed lifetime ECL.
    Applying a full year of PD to an exposure that matures in three months
    breaks that: there is no twelfth month in which to default. Capping the
    12-month horizon at the remaining life makes the two equal for short-dated
    exposures, which is the correct treatment.
    """
    horizon = max(0.0, min(maturity_years, 30.0))
    pd_12m = cumulative_pd(one_year_pd, min(1.0, horizon))
    pd_life = cumulative_pd(one_year_pd, horizon)
    return int(pd_12m * lgd * ead), int(pd_life * lgd * ead)


def iso(value: date | None) -> str:
    return value.isoformat() if value else ""


def stamp(rng: random.Random, base: date) -> str:
    moment = datetime(base.year, base.month, base.day, tzinfo=timezone.utc) + timedelta(
        hours=rng.randint(0, 23), minutes=rng.randint(0, 59)
    )
    return moment.isoformat().replace("+00:00", "Z")


@dataclass
class Defects:
    """Exactly what was injected, so the profiler can be held to account."""

    orphan_foreign_keys: dict[str, int] = field(default_factory=dict)
    duplicate_primary_keys: dict[str, int] = field(default_factory=dict)
    nulls_in_mandatory: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "orphan_foreign_keys": self.orphan_foreign_keys,
            "duplicate_primary_keys": self.duplicate_primary_keys,
            "nulls_in_mandatory": self.nulls_in_mandatory,
        }


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


class Generator:
    def __init__(self, customers: int, *, seed: int = SEED, inject_defects: bool = True) -> None:
        self.rng = random.Random(seed)
        self.n_customers = customers
        self.inject = inject_defects
        self.defects = Defects()
        self.tables: dict[str, list[dict[str, Any]]] = {}

    # -- customers -------------------------------------------------------

    def build_customers(self) -> None:
        rows: list[dict[str, Any]] = []
        for index in range(self.n_customers):
            rng = self.rng
            customer_type = weighted(rng, CUSTOMER_TYPES)
            grade = rng.choices([g for g, _ in MASTERSCALE], weights=GRADE_WEIGHTS, k=1)[0]
            pd_value = dict(MASTERSCALE)[grade]
            defaulted = grade == "D" or rng.random() < 0.012
            if defaulted:
                grade = "D"
                pd_value = 1.0
            default_date = (
                AS_OF - timedelta(days=rng.randint(15, 400)) if defaulted else None
            )
            industry_code, industry_desc = rng.choice(INDUSTRIES)
            onboarding = AS_OF - timedelta(days=rng.randint(200, 4200))

            rows.append(
                {
                    "customer_id": f"CUST{index + 1:07d}",
                    "customer_type": customer_type,
                    "customer_name": self._company_name(customer_type, index),
                    "short_name": f"CUST{index + 1:05d}",
                    "industry_code": industry_code,
                    "industry_desc": industry_desc,
                    "customer_segment": rng.choice(SEGMENTS[customer_type]),
                    "country_code": weighted(rng, COUNTRIES),
                    "domicile_country": weighted(rng, COUNTRIES),
                    "legal_entity_id": (
                        f"LEI{rng.randint(10**17, 10**18 - 1)}" if customer_type != "RETAIL" else ""
                    ),
                    "internal_rating": grade,
                    "external_rating": grade if customer_type == "CORPORATE" else "",
                    "rating_agency": (
                        rng.choice(["Moodys", "S&P", "Fitch"]) if customer_type == "CORPORATE" else ""
                    ),
                    "pd_band": self._pd_band(pd_value),
                    "is_defaulted": defaulted,
                    "default_date": default_date,
                    "watchlist_flag": defaulted or rng.random() < 0.06,
                    "relationship_manager": f"RM{rng.randint(1, 60):03d}",
                    "business_unit": rng.choice(["Retail Banking", "Business Banking", "Corporate Banking"]),
                    "group_parent_id": "",  # filled below
                    "onboarding_date": onboarding,
                    "last_review_date": AS_OF - timedelta(days=rng.randint(5, 420)),
                    "customer_status": "Closed" if rng.random() < 0.03 else "Active",
                    "created_at": stamp(rng, onboarding),
                    "updated_at": stamp(rng, AS_OF - timedelta(days=rng.randint(0, 60))),
                    "source_system": "CORE_BANKING",
                    # carried for downstream generation, dropped before writing
                    "_pd": pd_value,
                    "_grade": grade,
                }
            )

        # Connected-client groups: a slice of corporates parent up to another
        # corporate. This is the hierarchy the reference model draws.
        corporates = [r for r in rows if r["customer_type"] == "CORPORATE"]
        for row in corporates:
            if self.rng.random() < 0.35:
                parent = self.rng.choice(corporates)
                if parent["customer_id"] != row["customer_id"]:
                    row["group_parent_id"] = parent["customer_id"]

        self.tables["customer"] = rows

    def _company_name(self, customer_type: str, index: int) -> str:
        if customer_type == "RETAIL":
            first = self.rng.choice(
                ["Alex", "Priya", "Sam", "Chloe", "Marcus", "Nadia", "Tom", "Aisha", "Liam", "Grace"]
            )
            last = self.rng.choice(
                ["Okafor", "Bennett", "Ahmed", "Novak", "Silva", "Murray", "Kaur", "Fischer", "Rossi"]
            )
            return f"{first} {last}"
        stem = self.rng.choice(
            ["Northgate", "Blackwell", "Harborview", "Ridgeway", "Kestrel", "Fenwick", "Alderton"]
        )
        tail = self.rng.choice(["Holdings", "Trading", "Industries", "Group", "Partners", "Logistics"])
        suffix = "Ltd" if customer_type == "SME" else "PLC"
        return f"{stem} {tail} {suffix} {index % 97:02d}"

    @staticmethod
    def _pd_band(pd_value: float) -> str:
        for threshold, label in ((0.001, "0.00-0.10%"), (0.005, "0.10-0.50%"),
                                 (0.02, "0.50-2.00%"), (0.05, "2.00-5.00%"),
                                 (0.15, "5.00-15.00%"), (0.99, "15.00-99.99%")):
            if pd_value < threshold:
                return label
        return "Default"

    # -- facilities ------------------------------------------------------

    def build_facilities(self) -> None:
        rng = self.rng
        rows: list[dict[str, Any]] = []
        counter = 0

        for customer in self.tables["customer"]:
            for _ in range(rng.choices([1, 2, 3], weights=[65, 27, 8], k=1)[0]):
                counter += 1
                ftype, sub_product, committed, ccf = rng.choice(FACILITY_TYPES)
                limit = self._limit_for(customer["customer_type"], ftype)
                utilisation = min(1.0, max(0.0, rng.betavariate(2.2, 1.8)))
                drawn = int(limit * utilisation)
                undrawn = limit - drawn
                approval = customer["onboarding_date"] + timedelta(days=rng.randint(0, 900))
                start = approval + timedelta(days=rng.randint(1, 30))
                expiry = start + timedelta(days=rng.choice([365, 730, 1095, 3650, 9125]))
                syndicated = customer["customer_type"] == "CORPORATE" and rng.random() < 0.18
                currency = "GBP" if customer["country_code"] == "GB" else "EUR"

                rows.append(
                    {
                        "facility_id": f"FAC{counter:08d}",
                        "customer_id": customer["customer_id"],
                        "facility_reference": f"{ftype[:3].upper()}-{counter:06d}",
                        "facility_type": ftype,
                        "sub_product": sub_product,
                        "currency": currency,
                        "reporting_currency": "GBP",
                        "approved_limit": limit,
                        "drawn_amount": drawn,
                        "undrawn_amount": undrawn,
                        "credit_conversion_factor": ccf,
                        "contingent_liability_amt": int(undrawn * ccf),
                        "base_rate_type": rng.choice(["SONIA", "EURIBOR", "Base Rate", "Fixed"]),
                        "margin_rate": round(rng.uniform(0.85, 6.4), 3),
                        "effective_rate": 0.0,  # set below
                        "approval_date": approval,
                        "start_date": start,
                        "expiry_date": expiry,
                        "review_date": min(expiry, AS_OF + timedelta(days=rng.randint(-60, 300))),
                        "facility_status": "Expired" if expiry < AS_OF else "Active",
                        "is_committed": committed,
                        "is_syndicated": syndicated,
                        "syndicate_share_pct": round(rng.uniform(5, 45), 2) if syndicated else 100.0,
                        "created_at": stamp(rng, approval),
                        "updated_at": stamp(rng, AS_OF - timedelta(days=rng.randint(0, 45))),
                        "source_system": "LOAN_ORIGINATION",
                        "_ccf": ccf,
                        "_type": ftype,
                    }
                )
                base = {"SONIA": 4.7, "EURIBOR": 3.4, "Base Rate": 4.75, "Fixed": 0.0}[
                    rows[-1]["base_rate_type"]
                ]
                rows[-1]["effective_rate"] = round(base + rows[-1]["margin_rate"], 3)

        self.tables["credit_facility"] = rows

    def _limit_for(self, customer_type: str, facility_type: str) -> int:
        rng = self.rng
        if facility_type == "Mortgage":
            return int(rng.uniform(85_000, 850_000))
        if customer_type == "RETAIL":
            return int(rng.uniform(1_000, 45_000))
        if customer_type == "SME":
            return int(rng.uniform(25_000, 1_200_000))
        return int(rng.uniform(500_000, 40_000_000))

    # -- exposures -------------------------------------------------------

    def build_exposures(self) -> None:
        rng = self.rng
        customers = {c["customer_id"]: c for c in self.tables["customer"]}
        rows: list[dict[str, Any]] = []
        counter = 0

        for facility in self.tables["credit_facility"]:
            customer = customers[facility["customer_id"]]
            for _ in range(rng.choices([1, 2], weights=[78, 22], k=1)[0]):
                counter += 1
                rows.append(self._exposure(counter, customer, facility))

        # A slice of exposures with no originating facility — acquired through
        # portfolio purchase or migration. This is the real reason
        # credit_exposure.facility_id is nullable.
        for _ in range(max(4, len(rows) // 22)):
            counter += 1
            customer = rng.choice(self.tables["customer"])
            rows.append(self._exposure(counter, customer, None))

        self.tables["credit_exposure"] = rows

    def _exposure(
        self, counter: int, customer: dict[str, Any], facility: dict[str, Any] | None
    ) -> dict[str, Any]:
        rng = self.rng
        ftype = facility["_type"] if facility else rng.choice(list(PRODUCTS))
        product, sub_type, asset_class, collateral_type = (ftype, *PRODUCTS[ftype])

        if facility:
            original = max(1_000, int(facility["approved_limit"] * rng.uniform(0.4, 1.0)))
            currency = facility["currency"]
        else:
            original = int(rng.uniform(5_000, 400_000))
            currency = "GBP"

        origination = AS_OF - timedelta(days=rng.randint(90, 4_000))
        term_days = rng.choice([365, 730, 1_825, 3_650, 9_125])
        maturity = origination + timedelta(days=term_days)
        amortised = min(1.0, max(0.0, (AS_OF - origination).days / term_days))
        outstanding = max(0, int(original * (1 - amortised * rng.uniform(0.3, 1.0))))

        # Arrears follow default status, not a free-floating dice roll.
        if customer["is_defaulted"]:
            dpd = rng.randint(91, 720)
        elif rng.random() < 0.07:
            dpd = rng.choice([1, 5, 12, 31, 46, 62, 75])
        else:
            dpd = 0

        sicr = dpd >= 30 or customer["watchlist_flag"] or rng.random() < 0.04
        forbearance = sicr and rng.random() < 0.22

        if customer["is_defaulted"] or dpd >= 90:
            stage = 3
        elif sicr:
            stage = 2
        else:
            stage = 1

        pd_1y = customer["_pd"]
        maturity_years = max(0.25, (maturity - AS_OF).days / 365.25)
        lgd = 0.45  # refined once collateral is allocated
        ead = outstanding + int((facility["undrawn_amount"] * facility["_ccf"]) if facility else 0)
        ecl_12m, ecl_life = ecl_pair(pd_1y, lgd, ead, maturity_years)

        written_off = stage == 3 and rng.random() < 0.12
        rate = facility["effective_rate"] if facility else round(rng.uniform(3.0, 12.0), 3)

        return {
            "exposure_id": f"EXP{counter:08d}",
            "customer_id": customer["customer_id"],
            "facility_id": facility["facility_id"] if facility else "",
            "exposure_reference": f"ACC-{counter:08d}",
            "product_type": product,
            "product_sub_type": sub_type,
            "asset_class": asset_class,
            "collateral_type": collateral_type,
            "currency": currency,
            "original_amount": original,
            "outstanding_balance": outstanding,
            "accrued_interest": int(outstanding * rate / 100 / 12),
            "undrawn_balance": facility["undrawn_amount"] if facility else 0,
            "interest_rate": rate,
            "effective_interest_rate": round(rate + rng.uniform(0.05, 0.35), 3),
            "origination_date": origination,
            "maturity_date": maturity,
            "first_payment_date": origination + timedelta(days=30),
            "last_payment_date": AS_OF - timedelta(days=dpd if dpd else rng.randint(1, 31)),
            "ifrs9_stage": stage,
            "stage_change_date": (
                AS_OF - timedelta(days=rng.randint(1, 300)) if stage > 1 else None
            ),
            "sicr_flag": sicr,
            "forbearance_flag": forbearance,
            "days_past_due": dpd,
            "ecl_12m": ecl_12m,
            "ecl_lifetime": ecl_life,
            "exposure_status": (
                "Written Off" if written_off
                else "Non-Performing" if stage == 3
                else "Closed" if outstanding == 0
                else "Performing"
            ),
            "write_off_date": AS_OF - timedelta(days=rng.randint(1, 200)) if written_off else None,
            "write_off_amount": outstanding if written_off else None,
            "reporting_date": AS_OF,
            "created_at": stamp(rng, origination),
            "updated_at": stamp(rng, AS_OF),
            "source_system": "CORE_BANKING",
            "_pd": pd_1y,
            "_stage": stage,
            "_ead": ead,
            "_maturity_years": maturity_years,
            "_asset_class": asset_class,
        }

    # -- collateral ------------------------------------------------------

    def build_collateral(self) -> None:
        rng = self.rng
        rows: list[dict[str, Any]] = []
        counter = 0
        secured = [
            e for e in self.tables["credit_exposure"]
            if e["collateral_type"] != "Unsecured" and rng.random() < 0.72
        ]
        owners = {e["customer_id"] for e in secured}

        for customer_id in sorted(owners):
            counter += 1
            ctype, sub_type, basel_class, eligible, haircut = rng.choice(COLLATERAL_TYPES)
            market = int(rng.uniform(40_000, 3_500_000))
            own_haircut = round(min(0.6, haircut + rng.uniform(0.0, 0.08)), 4)
            valuation = AS_OF - timedelta(days=rng.randint(10, 900))
            released = rng.random() < 0.08

            rows.append(
                {
                    "collateral_id": f"COL{counter:08d}",
                    "customer_id": customer_id,
                    "collateral_reference": f"SEC-{counter:07d}",
                    "collateral_type": ctype,
                    "collateral_sub_type": sub_type,
                    "basel_collateral_class": basel_class,
                    "eligibility_flag": eligible,
                    "currency": "GBP",
                    "original_value": int(market * rng.uniform(0.85, 1.25)),
                    "market_value": market,
                    "valuation_date": valuation,
                    "valuation_method": rng.choice(["Full Appraisal", "Desktop", "Indexed", "AVM"]),
                    "next_valuation_date": valuation + timedelta(days=365),
                    "regulatory_haircut_pct": haircut,
                    "own_estimate_haircut": own_haircut,
                    "adjusted_value": int(market * (1 - own_haircut)),
                    "country_location": rng.choice([c for c, _ in COUNTRIES]),
                    "legal_charge_type": rng.choice(["First Charge", "Second Charge", "Floating Charge"]),
                    "registration_number": f"CH{rng.randint(10**7, 10**8 - 1)}",
                    "collateral_status": "Released" if released else "Active",
                    "pledge_date": valuation - timedelta(days=rng.randint(30, 1_200)),
                    # Typed STRING in the DDL while every other date is DATE.
                    # Written as a date-shaped string so the defect is visible
                    # in the data, not just asserted in the glossary.
                    "release_date": iso(AS_OF - timedelta(days=rng.randint(1, 300))) if released else "",
                    "created_at": stamp(rng, valuation),
                    "updated_at": stamp(rng, AS_OF),
                    "source_system": "COLLATERAL_MGT",
                    "_adjusted": int(market * (1 - own_haircut)),
                }
            )

        self.tables["collateral"] = rows
        self._allocate_collateral(secured)

    def _allocate_collateral(self, secured: list[dict[str, Any]]) -> None:
        """Spread each collateral item across its customer's exposures.

        Allocated value never exceeds the item's haircut-adjusted value — an
        over-allocated book would understate LGD, which is precisely the error
        a reviewer would look for.
        """
        rng = self.rng
        by_customer: dict[str, list[dict[str, Any]]] = {}
        for item in self.tables["collateral"]:
            by_customer.setdefault(item["customer_id"], []).append(item)

        exposures_by_customer: dict[str, list[dict[str, Any]]] = {}
        for exposure in secured:
            exposures_by_customer.setdefault(exposure["customer_id"], []).append(exposure)

        rows: list[dict[str, Any]] = []
        counter = 0
        cover: dict[str, int] = {}

        for customer_id, items in by_customer.items():
            exposures = exposures_by_customer.get(customer_id, [])
            if not exposures:
                continue
            for item in items:
                targets = rng.sample(exposures, k=min(len(exposures), rng.choice([1, 1, 2])))
                remaining = item["_adjusted"]
                for rank, exposure in enumerate(targets, start=1):
                    share = 1.0 / len(targets)
                    allocated = int(item["_adjusted"] * share)
                    allocated = min(allocated, remaining)
                    remaining -= allocated
                    counter += 1
                    effective = AS_OF - timedelta(days=rng.randint(30, 900))
                    rows.append(
                        {
                            "allocation_id": f"ALL{counter:08d}",
                            "collateral_id": item["collateral_id"],
                            "exposure_id": exposure["exposure_id"],
                            "allocated_value": allocated,
                            "allocation_pct": round(share * 100, 4),
                            "seniority_rank": rank,
                            "allocation_method": "Pro Rata" if len(targets) > 1 else "Full",
                            "effective_date": effective,
                            "expiry_date": effective + timedelta(days=rng.choice([730, 1_825, 3_650])),
                            "is_active": item["collateral_status"] == "Active",
                            "created_at": stamp(rng, effective),
                            "source_system": "COLLATERAL_MGT",
                        }
                    )
                    if rows[-1]["is_active"]:
                        cover[exposure["exposure_id"]] = cover.get(exposure["exposure_id"], 0) + allocated

        self.tables["collateral_allocation"] = rows

        # LGD now depends on realised collateral cover, so the mitigation data
        # actually influences the risk metrics rather than sitting inert.
        for exposure in self.tables["credit_exposure"]:
            covered = cover.get(exposure["exposure_id"], 0)
            ead = max(1, exposure["_ead"])
            ratio = min(1.0, covered / ead)
            exposure["_lgd"] = round(max(0.05, 0.45 - 0.35 * ratio), 4)
            exposure["_cover"] = covered
            exposure["ecl_12m"], exposure["ecl_lifetime"] = ecl_pair(
                exposure["_pd"], exposure["_lgd"], ead, exposure["_maturity_years"]
            )

    # -- risk -------------------------------------------------------------

    def build_risk(self) -> None:
        rng = self.rng
        customers = {c["customer_id"]: c for c in self.tables["customer"]}
        assessments: list[dict[str, Any]] = []
        snapshots: list[dict[str, Any]] = []
        counter = 0

        for customer in self.tables["customer"]:
            counter += 1
            assessed = AS_OF - timedelta(days=rng.randint(10, 400))
            override = rng.random() < 0.09
            assessments.append(
                {
                    "assessment_id": f"ASM{counter:08d}",
                    "customer_id": customer["customer_id"],
                    # Customer-level rating: no single exposure applies. This is
                    # why risk_assessment.exposure_id is nullable.
                    "exposure_id": "",
                    "model_id": "MDL-PD-RETAIL-01",
                    "model_name": f"{customer['customer_type'].title()} PD Scorecard",
                    "model_version": round(rng.choice([2.1, 2.3, 3.0, 3.1]), 2),
                    "model_type": rng.choice(["Application Scorecard", "Behavioural", "Expert Judgement"]),
                    "assessment_type": rng.choice(["Origination", "Annual Review", "Ad Hoc"]),
                    "rating_grade": customer["_grade"],
                    "rating_score": round(max(0.0, 900 - customer["_pd"] * 1400 + rng.uniform(-30, 30)), 2),
                    "pd_point_estimate": round(customer["_pd"], 6),
                    "pd_lower_bound": round(customer["_pd"] * 0.72, 6),
                    "pd_upper_bound": round(min(1.0, customer["_pd"] * 1.34), 6),
                    "pd_through_the_cycle": round(customer["_pd"], 6),
                    "pd_point_in_time": round(min(1.0, customer["_pd"] * rng.uniform(0.8, 1.35)), 6),
                    "assessed_by": f"ANALYST{rng.randint(1, 40):03d}",
                    "approved_by": f"APPROVER{rng.randint(1, 12):03d}",
                    "assessment_date": assessed,
                    "valid_from": assessed,
                    "valid_to": assessed + timedelta(days=365),
                    "override_flag": override,
                    "override_reason": "Analyst judgement on sector outlook" if override else "",
                    "created_at": stamp(rng, assessed),
                    "source_system": "RISK_ENGINE",
                }
            )

        # Exposure-level assessments for the riskier book.
        for exposure in self.tables["credit_exposure"]:
            if exposure["_stage"] == 1 and rng.random() > 0.18:
                continue
            counter += 1
            customer = customers[exposure["customer_id"]]
            assessed = AS_OF - timedelta(days=rng.randint(5, 200))
            assessments.append(
                {
                    "assessment_id": f"ASM{counter:08d}",
                    "customer_id": exposure["customer_id"],
                    "exposure_id": exposure["exposure_id"],
                    "model_id": "MDL-PD-EXP-02",
                    "model_name": "Exposure Behavioural Model",
                    "model_version": 1.4,
                    "model_type": "Behavioural",
                    "assessment_type": "Monitoring",
                    "rating_grade": customer["_grade"],
                    "rating_score": round(max(0.0, 880 - exposure["_pd"] * 1400), 2),
                    "pd_point_estimate": round(exposure["_pd"], 6),
                    "pd_lower_bound": round(exposure["_pd"] * 0.75, 6),
                    "pd_upper_bound": round(min(1.0, exposure["_pd"] * 1.3), 6),
                    "pd_through_the_cycle": round(exposure["_pd"], 6),
                    "pd_point_in_time": round(min(1.0, exposure["_pd"] * rng.uniform(0.85, 1.4)), 6),
                    "assessed_by": "AUTOMATED",
                    "approved_by": "AUTOMATED",
                    "assessment_date": assessed,
                    "valid_from": assessed,
                    "valid_to": assessed + timedelta(days=90),
                    "override_flag": False,
                    "override_reason": "",
                    "created_at": stamp(rng, assessed),
                    "source_system": "RISK_ENGINE",
                }
            )

        # Snapshots across three month-ends, so the reporting grain is visible.
        counter = 0
        for reporting_date in REPORTING_DATES:
            run_id = f"RUN-{reporting_date:%Y%m}-01"
            for exposure in self.tables["credit_exposure"]:
                counter += 1
                pd_value = exposure["_pd"]
                lgd = exposure.get("_lgd", 0.45)
                ead = exposure["_ead"]
                stage = exposure["_stage"]
                years = exposure["_maturity_years"]
                ecl_12m, ecl_life = ecl_pair(pd_value, lgd, ead, years)
                risk_weight = self._risk_weight(exposure["_asset_class"], pd_value, lgd)
                rwa = int(ead * risk_weight)

                snapshots.append(
                    {
                        "metric_id": f"MET{counter:09d}",
                        "exposure_id": exposure["exposure_id"],
                        "customer_id": exposure["customer_id"],
                        "reporting_date": reporting_date,
                        "pd_value": round(pd_value, 6),
                        "pd_type": "Point in Time",
                        "lgd_value": lgd,
                        "lgd_type": "Downturn",
                        "ead_value": ead,
                        "maturity_years": round(years, 3),
                        "ecl_12m": ecl_12m,
                        "ecl_lifetime": ecl_life,
                        "ecl_applied": ecl_12m if stage == 1 else ecl_life,
                        "discount_rate": exposure["effective_interest_rate"],
                        "ifrs9_stage": stage,
                        "rwa_amount": rwa,
                        "capital_requirement": int(rwa * 0.08),
                        "risk_weight_pct": round(risk_weight * 100, 4),
                        "approach": "Advanced IRB",
                        "pd_model_version": "3.1",
                        "lgd_model_version": "2.4",
                        "calculation_run_id": run_id,
                        "created_at": stamp(rng, reporting_date),
                        "source_system": "RISK_ENGINE",
                    }
                )

        self.tables["risk_assessment"] = assessments
        self.tables["risk_metric_snapshot"] = snapshots

    @staticmethod
    def _risk_weight(asset_class: str, pd_value: float, lgd: float) -> float:
        """A simplified IRB-style risk weight — monotonic in PD and LGD."""
        floor = {"Retail Residential Mortgage": 0.03, "Qualifying Revolving Retail": 0.02}.get(
            asset_class, 0.05
        )
        return min(12.5, max(floor, lgd * (0.6 + 9.0 * pd_value)))

    # -- events -----------------------------------------------------------

    def build_events(self) -> None:
        rng = self.rng
        customers = {c["customer_id"]: c for c in self.tables["customer"]}
        rows: list[dict[str, Any]] = []
        counter = 0

        for exposure in self.tables["credit_exposure"]:
            customer = customers[exposure["customer_id"]]
            if exposure["days_past_due"] == 0 and not customer["is_defaulted"]:
                if rng.random() > 0.03:
                    continue

            counter += 1
            defaulted = customer["is_defaulted"]
            # A defaulted customer's event date is their default date, so the
            # two tables agree rather than telling different stories.
            event_date = (
                customer["default_date"] if defaulted and customer["default_date"]
                else AS_OF - timedelta(days=rng.randint(5, 500))
            )
            event_type = "Default" if defaulted else rng.choice(EVENT_TYPES[:1] + EVENT_TYPES[2:])
            resolved = rng.random() < 0.35
            recovery = int(exposure["outstanding_balance"] * rng.uniform(0.05, 0.7)) if defaulted else 0

            rows.append(
                {
                    "event_id": f"EVT{counter:08d}",
                    "customer_id": customer["customer_id"],
                    "exposure_id": exposure["exposure_id"],
                    "event_type": event_type,
                    "restructure_type": (
                        rng.choice(["Payment Holiday", "Term Extension", "Rate Reduction"])
                        if event_type == "Restructuring" else ""
                    ),
                    "default_definition": (
                        "90 Days Past Due" if exposure["days_past_due"] >= 90
                        else "Unlikeliness to Pay" if defaulted else ""
                    ),
                    "event_date": event_date,
                    "identification_date": event_date + timedelta(days=rng.randint(0, 14)),
                    "resolution_date": (
                        event_date + timedelta(days=rng.randint(20, 400)) if resolved else None
                    ),
                    "days_past_due": exposure["days_past_due"],
                    "past_due_amount": int(exposure["outstanding_balance"] * rng.uniform(0.01, 0.18)),
                    "exposure_at_event": exposure["outstanding_balance"],
                    "concession_flag": event_type == "Restructuring",
                    "recovery_amount": recovery,
                    "loss_amount": max(0, exposure["outstanding_balance"] - recovery) if defaulted else 0,
                    "event_status": "Resolved" if resolved else "Open",
                    "created_at": stamp(rng, event_date),
                    "updated_at": stamp(rng, AS_OF),
                    "source_system": "RISK_ENGINE",
                }
            )

        # Customer-level events with no exposure: bankruptcy, watchlist entry.
        for customer in self.tables["customer"]:
            if not customer["watchlist_flag"] or rng.random() > 0.4:
                continue
            counter += 1
            event_date = AS_OF - timedelta(days=rng.randint(10, 500))
            rows.append(
                {
                    "event_id": f"EVT{counter:08d}",
                    "customer_id": customer["customer_id"],
                    "exposure_id": "",
                    "event_type": "Watchlist Entry",
                    "restructure_type": "",
                    "default_definition": "",
                    "event_date": event_date,
                    "identification_date": event_date,
                    "resolution_date": None,
                    "days_past_due": 0,
                    "past_due_amount": 0,
                    "exposure_at_event": 0,
                    "concession_flag": False,
                    "recovery_amount": 0,
                    "loss_amount": 0,
                    "event_status": "Open",
                    "created_at": stamp(rng, event_date),
                    "updated_at": stamp(rng, AS_OF),
                    "source_system": "RISK_ENGINE",
                }
            )

        self.tables["credit_event"] = rows

    # -- defects ----------------------------------------------------------

    def inject_defects(self) -> None:
        """Plant a known number of integrity violations.

        These are what the profiler is measured against. Without them a passing
        profile proves nothing — it could equally mean the checks never ran.
        """
        if not self.inject:
            return
        rng = self.rng

        # Orphaned foreign keys: exposures pointing at a facility that is not there.
        exposures = [e for e in self.tables["credit_exposure"] if e["facility_id"]]
        orphans = min(12, len(exposures))
        for exposure in rng.sample(exposures, k=orphans):
            exposure["facility_id"] = f"FAC{99_000_000 + rng.randint(1, 9999):08d}"
        self.defects.orphan_foreign_keys["credit_exposure.facility_id"] = orphans

        allocations = self.tables["collateral_allocation"]
        alloc_orphans = min(5, len(allocations))
        for allocation in rng.sample(allocations, k=alloc_orphans):
            allocation["collateral_id"] = f"COL{99_000_000 + rng.randint(1, 9999):08d}"
        self.defects.orphan_foreign_keys["collateral_allocation.collateral_id"] = alloc_orphans

        # Duplicate primary keys: the constraint is NOT ENFORCED, so nothing
        # in BigQuery would have stopped this happening for real.
        customers = self.tables["customer"]
        duplicates = 3
        for source in rng.sample(customers[: len(customers) // 2], k=duplicates):
            clone = dict(source)
            clone["customer_name"] = f"{clone['customer_name']} (duplicate record)"
            clone["source_system"] = "LEGACY_MIGRATION"
            customers.append(clone)
        self.defects.duplicate_primary_keys["customer.customer_id"] = duplicates

        # Nulls in a column the glossary marks mandatory.
        collateral = self.tables["collateral"]
        blanked = max(1, len(collateral) // 22)
        for item in rng.sample(collateral, k=min(blanked, len(collateral))):
            item["market_value"] = None
        self.defects.nulls_in_mandatory["collateral.market_value"] = min(blanked, len(collateral))

    def run(self) -> None:
        self.build_customers()
        self.build_facilities()
        self.build_exposures()
        self.build_collateral()
        self.build_risk()
        self.build_events()
        self.inject_defects()


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def format_value(value: Any, data_type: str) -> str:
    """Render one value in BigQuery's CSV dialect."""
    if value is None or value == "":
        return ""
    if data_type == "BOOL":
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def write_csv(path: Path, table: ParsedTable, rows: list[dict[str, Any]]) -> int:
    """Write rows in the DDL's column order, so the file loads without mapping."""
    columns = [c.name for c in table.columns]
    types = {c.name: c.data_type for c in table.columns}

    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([format_value(row.get(c), types[c]) for c in columns])
    return len(rows)


def write_bq_schema(path: Path, table: ParsedTable) -> None:
    """A BigQuery load schema derived from the same DDL the model came from."""
    path.write_text(
        json.dumps(
            [
                {"name": c.name, "type": c.data_type, "mode": c.mode, "description": c.description or ""}
                for c in table.columns
            ],
            indent=2,
        ),
        encoding="utf-8",
    )


def write_loader(path: Path, project: str, dataset: str, table_names: list[str]) -> None:
    lines = [
        "#!/usr/bin/env bash",
        "# Load the generated demo data into BigQuery.",
        "#   ./bq_load.sh [PROJECT] [DATASET]",
        "#",
        "# Schemas are generated from the same DDL the data model is built from,",
        "# so the loader and the model cannot disagree about column order or types.",
        "set -euo pipefail",
        "",
        f'PROJECT="${{1:-{project}}}"',
        f'DATASET="${{2:-{dataset}}}"',
        'HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',
        "",
        'echo "Loading into ${PROJECT}.${DATASET}"',
        "",
    ]
    for name in table_names:
        lines += [
            f'echo "  {name}"',
            f'bq load --project_id="${{PROJECT}}" --source_format=CSV --skip_leading_rows=1 \\',
            f'  --replace --schema="${{HERE}}/schemas/{name}.json" \\',
            f'  "${{DATASET}}.{name}" "${{HERE}}/{name}.csv"',
            "",
        ]
    lines.append('echo "Done."')
    path.write_text("\n".join(lines), encoding="utf-8")
    path.chmod(0o755)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=list(SCALES), default="small")
    parser.add_argument("--out", type=Path, default=BACKEND / "data" / "demo")
    parser.add_argument("--ddl", type=Path, default=BACKEND / "data" / "ddl" / "credit_risk.sql")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--no-inject-defects",
        action="store_true",
        help="Generate a clean dataset with no integrity violations.",
    )
    args = parser.parse_args()

    parsed = parse_ddl_file(args.ddl)
    tables = {t.name: t for t in parsed.tables}

    generator = Generator(
        SCALES[args.scale], seed=args.seed, inject_defects=not args.no_inject_defects
    )
    generator.run()

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "schemas").mkdir(exist_ok=True)

    print(f"\nGenerating credit-risk demo data (scale={args.scale}, seed={args.seed})")
    print(f"  Output: {args.out.relative_to(REPO_ROOT)}/\n")

    total = 0
    for name in [
        "customer", "credit_facility", "credit_exposure", "collateral",
        "collateral_allocation", "risk_assessment", "risk_metric_snapshot", "credit_event",
    ]:
        table = tables.get(name)
        if table is None:
            print(f"  WARNING: {name} is not in the DDL; skipping.", file=sys.stderr)
            continue
        count = write_csv(args.out / f"{name}.csv", table, generator.tables[name])
        write_bq_schema(args.out / "schemas" / f"{name}.json", table)
        total += count
        print(f"  {name:<24} {count:>8,} rows")

    write_loader(
        args.out / "bq_load.sh",
        parsed.project or "your-project",
        parsed.dataset or "your_dataset",
        [t for t in tables if t in generator.tables],
    )
    (args.out / "_defects.json").write_text(
        json.dumps(generator.defects.to_dict(), indent=2), encoding="utf-8"
    )

    print(f"\n  {total:,} rows total")
    if generator.inject:
        print("\n  Injected defects (the profiler should find exactly these):")
        for kind, entries in generator.defects.to_dict().items():
            for target, count in entries.items():
                print(f"    {kind:<24} {target:<40} {count}")
    else:
        print("\n  Clean dataset: no defects injected.")
    print(f"\n  Load into BigQuery with: {(args.out / 'bq_load.sh').relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
