"""Tests for the synthetic credit-risk generator.

Two things are being checked, and the second is the one that would otherwise go
unnoticed:

1. With defects switched off, the data is referentially and arithmetically
   sound — every foreign key resolves, every primary key is unique, and the
   IFRS 9 and Basel figures follow their own rules.
2. With defects switched on, exactly the recorded number of violations appear.
   Generating a dataset that is *supposed* to be broken and being unable to say
   how broken makes it useless as a test of the profiler.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from generate_demo_data import (  # noqa: E402
    AS_OF,
    REPORTING_DATES,
    Generator,
    cumulative_pd,
    ecl_pair,
)

# Small enough to keep the suite quick, large enough that the weighted draws
# actually exercise every branch.
TEST_CUSTOMERS = 120


@pytest.fixture(scope="module")
def clean() -> Generator:
    generator = Generator(TEST_CUSTOMERS, inject_defects=False)
    generator.run()
    return generator


@pytest.fixture(scope="module")
def defective() -> Generator:
    generator = Generator(TEST_CUSTOMERS, inject_defects=True)
    generator.run()
    return generator


def _values(generator: Generator, table: str, column: str) -> set:
    return {row[column] for row in generator.tables[table] if row[column]}


# ---------------------------------------------------------------------------
# Referential integrity
# ---------------------------------------------------------------------------


FOREIGN_KEYS = [
    ("credit_facility", "customer_id", "customer", "customer_id"),
    ("credit_exposure", "customer_id", "customer", "customer_id"),
    ("credit_exposure", "facility_id", "credit_facility", "facility_id"),
    ("collateral", "customer_id", "customer", "customer_id"),
    ("collateral_allocation", "collateral_id", "collateral", "collateral_id"),
    ("collateral_allocation", "exposure_id", "credit_exposure", "exposure_id"),
    ("risk_assessment", "customer_id", "customer", "customer_id"),
    ("risk_assessment", "exposure_id", "credit_exposure", "exposure_id"),
    ("risk_metric_snapshot", "customer_id", "customer", "customer_id"),
    ("risk_metric_snapshot", "exposure_id", "credit_exposure", "exposure_id"),
    ("credit_event", "customer_id", "customer", "customer_id"),
    ("credit_event", "exposure_id", "credit_exposure", "exposure_id"),
]


@pytest.mark.parametrize("child,child_col,parent,parent_col", FOREIGN_KEYS)
def test_clean_data_has_no_orphans(clean, child, child_col, parent, parent_col) -> None:
    parents = _values(clean, parent, parent_col)
    orphans = [
        row[child_col]
        for row in clean.tables[child]
        if row[child_col] and row[child_col] not in parents
    ]
    assert orphans == []


@pytest.mark.parametrize(
    "table,key",
    [
        ("customer", "customer_id"),
        ("credit_facility", "facility_id"),
        ("credit_exposure", "exposure_id"),
        ("collateral", "collateral_id"),
        ("collateral_allocation", "allocation_id"),
        ("risk_assessment", "assessment_id"),
        ("risk_metric_snapshot", "metric_id"),
        ("credit_event", "event_id"),
    ],
)
def test_clean_data_has_unique_primary_keys(clean, table, key) -> None:
    keys = [row[key] for row in clean.tables[table]]
    assert len(keys) == len(set(keys))


def test_generation_is_deterministic() -> None:
    """A fixed seed must give byte-identical data, or nothing below is stable."""
    first = Generator(60, seed=99, inject_defects=True)
    first.run()
    second = Generator(60, seed=99, inject_defects=True)
    second.run()
    assert first.tables == second.tables
    assert first.defects.to_dict() == second.defects.to_dict()


# ---------------------------------------------------------------------------
# Injected defects
# ---------------------------------------------------------------------------


def test_defects_are_recorded_exactly(defective) -> None:
    recorded = defective.defects.to_dict()

    for target, expected in recorded["orphan_foreign_keys"].items():
        child, column = target.split(".")
        parent, parent_col = next(
            (p, pc) for c, cc, p, pc in FOREIGN_KEYS if c == child and cc == column
        )
        parents = _values(defective, parent, parent_col)
        orphans = sum(
            1 for row in defective.tables[child] if row[column] and row[column] not in parents
        )
        assert orphans == expected

    for target, expected in recorded["duplicate_primary_keys"].items():
        table, column = target.split(".")
        keys = [row[column] for row in defective.tables[table]]
        assert len(keys) - len(set(keys)) == expected

    for target, expected in recorded["nulls_in_mandatory"].items():
        table, column = target.split(".")
        assert sum(1 for row in defective.tables[table] if row[column] is None) == expected


def test_clean_generation_records_no_defects(clean) -> None:
    assert clean.defects.to_dict() == {
        "orphan_foreign_keys": {},
        "duplicate_primary_keys": {},
        "nulls_in_mandatory": {},
    }


# ---------------------------------------------------------------------------
# The numbers have to hang together
# ---------------------------------------------------------------------------


def test_ifrs9_stage_follows_from_arrears_and_sicr(clean) -> None:
    """Staging is a rule, not a draw. Arrears and SICR determine it."""
    defaulted = {c["customer_id"] for c in clean.tables["customer"] if c["is_defaulted"]}
    for row in clean.tables["credit_exposure"]:
        stage, dpd = row["ifrs9_stage"], row["days_past_due"]
        if row["customer_id"] in defaulted or dpd >= 90:
            assert stage == 3, row
        elif row["sicr_flag"] or dpd >= 30:
            assert stage == 2, row
        else:
            assert stage == 1, row


def test_twelve_month_ecl_never_exceeds_lifetime(clean) -> None:
    """Under IFRS 9 the 12-month ECL is a portion of the lifetime figure.

    It is the losses from defaults in the next twelve months, so it cannot be
    larger than the losses from defaults over the whole remaining life. The two
    are equal for exposures maturing within the year, which is why this is a
    ``<=`` and not a ``<``.
    """
    rows = clean.tables["risk_metric_snapshot"]
    assert rows, "no snapshots generated"
    assert all(row["ecl_12m"] <= row["ecl_lifetime"] for row in rows)
    # And the inequality must be strict somewhere, or the horizon logic is
    # collapsing everything to a single number.
    assert any(row["ecl_12m"] < row["ecl_lifetime"] for row in rows)


def test_applied_ecl_matches_the_stage(clean) -> None:
    for row in clean.tables["risk_metric_snapshot"]:
        expected = row["ecl_12m"] if row["ifrs9_stage"] == 1 else row["ecl_lifetime"]
        assert row["ecl_applied"] == expected


def test_collateral_reduces_loss_given_default(clean) -> None:
    """LGD must respond to collateral, or the allocation table is decoration."""
    allocated = {a["exposure_id"] for a in clean.tables["collateral_allocation"]}
    secured = [r for r in clean.tables["risk_metric_snapshot"] if r["exposure_id"] in allocated]
    unsecured = [
        r for r in clean.tables["risk_metric_snapshot"] if r["exposure_id"] not in allocated
    ]
    assert secured and unsecured
    mean = lambda rows: sum(r["lgd_value"] for r in rows) / len(rows)  # noqa: E731
    assert mean(secured) < mean(unsecured)


def test_defaulted_customers_have_a_matching_credit_event(clean) -> None:
    defaulted = {c["customer_id"] for c in clean.tables["customer"] if c["is_defaulted"]}
    with_default_event = {
        e["customer_id"] for e in clean.tables["credit_event"] if e["event_type"] == "Default"
    }
    assert defaulted <= with_default_event


def test_snapshots_span_every_reporting_date(clean) -> None:
    dates = {r["reporting_date"] for r in clean.tables["risk_metric_snapshot"]}
    assert dates == set(REPORTING_DATES)


def test_defaulted_customers_are_graded_d(clean) -> None:
    defaulted = [c for c in clean.tables["customer"] if c["is_defaulted"]]
    assert defaulted, "no defaults generated at this scale"
    for customer in defaulted:
        assert customer["internal_rating"] == "D"
        assert customer["pd_band"] == "Default"
        assert customer["default_date"] is not None
        assert customer["default_date"] <= AS_OF


# ---------------------------------------------------------------------------
# The arithmetic behind the figures
# ---------------------------------------------------------------------------


def test_cumulative_pd_is_monotonic_and_bounded() -> None:
    assert cumulative_pd(0.05, 0) == pytest.approx(0.0)
    assert cumulative_pd(0.05, 1) == pytest.approx(0.05)
    assert cumulative_pd(0.05, 5) > cumulative_pd(0.05, 1)
    assert cumulative_pd(0.9, 30) <= 1.0


def test_ecl_pair_caps_the_twelve_month_horizon_at_remaining_life() -> None:
    """An exposure maturing in three months cannot default over a full year."""
    short = ecl_pair(0.10, 0.45, 1_000_000, maturity_years=0.25)
    assert short[0] == short[1]

    long = ecl_pair(0.10, 0.45, 1_000_000, maturity_years=5.0)
    assert long[0] < long[1]
