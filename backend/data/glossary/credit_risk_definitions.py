"""Curated business meaning for the credit-risk warehouse.

This is the human-authored half of the glossary. The *structure* — which tables
and columns exist, and their physical types — comes from parsing the DDL, so
the two cannot drift: ``scripts/build_glossary.py`` fails loudly if the DDL
contains a column this file does not describe.

Definitions are written for a credit-risk audience and cite the framework the
column actually serves (IFRS 9 for staging and ECL, Basel III / CRR for the IRB
parameters and collateral treatment) rather than restating the column name.

``confidence`` is honest about provenance:
  High   — the DDL carries a description, or the term is standard in the domain
  Medium — the meaning is strongly implied by naming and surrounding columns
  Low    — a genuine guess that a data steward must confirm
"""

from __future__ import annotations

from typing import NamedTuple


class Meaning(NamedTuple):
    term: str
    definition: str
    tag: str = ""
    confidence: str = "High"
    source: str = "Column naming convention"
    open_question: str = ""
    nullable: str = "YES"


# ---------------------------------------------------------------------------
# Entity-level metadata
# ---------------------------------------------------------------------------

ENTITIES: dict[str, tuple[str, str, str]] = {
    # table: (business entity, business domain, entity definition)
    "customer": (
        "Customer",
        "Party",
        "A borrowing party — retail individual or corporate legal entity — that the bank "
        "has onboarded and against which credit exposure may be held.",
    ),
    "credit_facility": (
        "Credit Facility",
        "Credit Origination",
        "An approved lending limit granted to a customer. The facility is the contractual "
        "envelope; drawings against it become exposures.",
    ),
    "credit_exposure": (
        "Credit Exposure",
        "Exposure & Balances",
        "An outstanding credit obligation carrying default risk, tracked at account level "
        "with its IFRS 9 stage and expected credit loss.",
    ),
    "collateral": (
        "Collateral",
        "Credit Risk Mitigation",
        "An asset pledged as security against credit exposure, reducing loss given default "
        "where it meets CRR eligibility conditions.",
    ),
    "collateral_allocation": (
        "Collateral Allocation",
        "Credit Risk Mitigation",
        "The apportionment of a collateral item's value across the exposures it secures, "
        "resolving the many-to-many relationship between them.",
    ),
    "risk_assessment": (
        "Risk Assessment",
        "Risk Measurement",
        "The outcome of a rating model or scorecard run — the probability of default and "
        "rating grade assigned to a customer or exposure, with its validity window.",
    ),
    "risk_metric_snapshot": (
        "Risk Metric Snapshot",
        "Risk Measurement",
        "Point-in-time regulatory and accounting risk measures (PD, LGD, EAD, ECL, RWA) "
        "for one exposure at one reporting date.",
    ),
    "credit_event": (
        "Credit Event",
        "Credit Events",
        "A discrete deterioration or recovery event on a customer or exposure — default, "
        "delinquency, restructuring, or watchlist entry.",
    ),
}


# ---------------------------------------------------------------------------
# Columns shared across tables — applied wherever the name appears unless the
# table overrides it. Keeps ~40 repeated definitions consistent.
# ---------------------------------------------------------------------------

COMMON: dict[str, Meaning] = {
    "created_at": Meaning(
        "Record Created Timestamp",
        "Technical audit timestamp for when the row was first written to the warehouse. "
        "Not a business event date.",
        confidence="High",
        nullable="YES",
    ),
    "updated_at": Meaning(
        "Record Updated Timestamp",
        "Technical audit timestamp for the most recent change to the row.",
        confidence="High",
    ),
    "source_system": Meaning(
        "Source System",
        "Identifier of the originating operational system, used for lineage and for "
        "resolving conflicts when the same entity arrives from several feeds.",
        tag="BCBS239",
        confidence="High",
    ),
    "currency": Meaning(
        "Currency Code",
        "ISO 4217 currency of the monetary amounts on this record. Amounts are not "
        "comparable across rows without conversion to the reporting currency.",
        tag="FINREP",
        confidence="High",
    ),
    "customer_id": Meaning(
        "Customer Identifier",
        "Foreign key to the customer that owns this record.",
        tag="AnaCredit",
        confidence="High",
        source="DDL foreign key constraint",
        nullable="NO",
    ),
    "exposure_id": Meaning(
        "Exposure Identifier",
        "Foreign key to the credit exposure this record relates to.",
        tag="AnaCredit",
        confidence="High",
        source="DDL foreign key constraint",
        nullable="NO",
    ),
    "reporting_date": Meaning(
        "Reporting Date",
        "The as-of date the record represents for regulatory and accounting reporting. "
        "Defines the reporting period the row belongs to.",
        tag="FINREP/COREP",
        confidence="High",
        nullable="NO",
    ),
    "ifrs9_stage": Meaning(
        "IFRS 9 Impairment Stage",
        "IFRS 9 ECL stage: 1 = performing (12-month ECL), 2 = significant increase in "
        "credit risk (lifetime ECL, not credit-impaired), 3 = credit-impaired "
        "(lifetime ECL). Drives which loss allowance is recognised.",
        tag="IFRS9",
        confidence="High",
        source="IFRS 9 §5.5",
        nullable="NO",
    ),
    "ecl_12m": Meaning(
        "12-Month Expected Credit Loss",
        "Expected credit loss from default events possible within 12 months of the "
        "reporting date. The recognised allowance for Stage 1 exposures.",
        tag="IFRS9",
        confidence="High",
        source="IFRS 9 §5.5.5",
        open_question="Stored as INT64. Confirm whether amounts are minor units (cents) "
        "or whether precision is being lost against a decimal source.",
    ),
    "ecl_lifetime": Meaning(
        "Lifetime Expected Credit Loss",
        "Expected credit loss from all possible default events over the remaining life of "
        "the exposure. The recognised allowance for Stage 2 and Stage 3.",
        tag="IFRS9",
        confidence="High",
        source="IFRS 9 §5.5.3",
    ),
    "days_past_due": Meaning(
        "Days Past Due",
        "Count of consecutive days a contractual payment has been overdue. The 30-day "
        "threshold is a rebuttable SICR trigger; 90 days is the Basel default backstop.",
        tag="IFRS9;BaselIII-IRB",
        confidence="High",
        source="CRR Art. 178",
    ),
}


# ---------------------------------------------------------------------------
# Table-specific columns
# ---------------------------------------------------------------------------

COLUMNS: dict[str, dict[str, Meaning]] = {
    "customer": {
        "customer_id": Meaning(
            "Customer Identifier",
            "Unique, non-reusable identifier for a customer or counterparty across the "
            "credit-risk domain. Primary key.",
            tag="AnaCredit", source="DDL description", nullable="NO",
        ),
        "customer_type": Meaning(
            "Customer Type",
            "Classification of the counterparty as retail individual, sole trader, SME, or "
            "corporate. Determines which Basel exposure class and rating model apply.",
            tag="BaselIII-IRB", nullable="NO",
        ),
        "customer_name": Meaning(
            "Customer Legal Name",
            "Registered legal name of the counterparty.",
            tag="PII;AnaCredit", nullable="NO",
        ),
        "short_name": Meaning(
            "Customer Short Name",
            "Abbreviated trading or display name used in operational screens and reports.",
            tag="PII", confidence="Medium",
        ),
        "industry_code": Meaning(
            "Industry Classification Code",
            "Standard industry classification of the counterparty, used for sector "
            "concentration limits and risk-weight assignment.",
            tag="AnaCredit", confidence="Medium",
            open_question="Which code list — NACE, SIC, or an internal scheme? Not derivable "
            "from the schema and it changes how sector concentration is aggregated.",
        ),
        "industry_desc": Meaning(
            "Industry Description",
            "Human-readable description corresponding to the industry classification code.",
            confidence="High",
        ),
        "customer_segment": Meaning(
            "Customer Segment",
            "Internal commercial segmentation (for example Mass Retail, Affluent, Business "
            "Banking) used for portfolio slicing and pricing.",
            confidence="Medium",
        ),
        "country_code": Meaning(
            "Country Code",
            "ISO 3166 country of the counterparty, used for country-risk concentration.",
            tag="AnaCredit", confidence="High",
        ),
        "domicile_country": Meaning(
            "Country of Domicile",
            "Country of legal domicile, which may differ from the operating country and "
            "governs the applicable legal and insolvency regime.",
            tag="AnaCredit", confidence="Medium",
            open_question="Overlaps with country_code. Confirm which one drives country-risk "
            "concentration reporting so the two are not double-counted.",
        ),
        "legal_entity_id": Meaning(
            "Legal Entity Identifier",
            "External legal entity identifier (LEI) for the counterparty, where one exists.",
            tag="AnaCredit", confidence="Medium",
        ),
        "internal_rating": Meaning(
            "Internal Rating Grade",
            "The bank's own credit rating grade for the customer on its internal masterscale, "
            "produced by the IRB rating model.",
            tag="BaselIII-IRB", nullable="NO",
        ),
        "external_rating": Meaning(
            "External Credit Rating",
            "Rating assigned by an external credit assessment institution, used under the "
            "standardised approach and for benchmarking internal grades.",
            tag="CRR", confidence="High",
        ),
        "rating_agency": Meaning(
            "Rating Agency",
            "The external credit assessment institution that issued the external rating.",
            tag="CRR", confidence="High",
        ),
        "pd_band": Meaning(
            "Probability of Default Band",
            "Banded grouping of the customer's PD, used for reporting where the continuous "
            "estimate is too granular.",
            tag="BaselIII-IRB", confidence="Medium",
            open_question="Overlaps with internal_rating. Confirm whether the band is derived "
            "from the rating grade or maintained independently — if independent, the two can "
            "disagree for the same customer.",
        ),
        "is_defaulted": Meaning(
            "Default Flag",
            "Indicates the customer currently meets the regulatory definition of default: "
            "unlikeliness to pay, or more than 90 days past due on a material obligation.",
            tag="BaselIII-IRB;IFRS9", source="CRR Art. 178", nullable="NO",
        ),
        "default_date": Meaning(
            "Default Date",
            "Date the customer was first classified as in default under CRR Art. 178.",
            tag="BaselIII-IRB", source="CRR Art. 178",
            open_question="Relationship to credit_event.event_date for the corresponding "
            "default event is not enforced. Confirm which is authoritative when they differ.",
        ),
        "watchlist_flag": Meaning(
            "Watchlist Flag",
            "Indicates the customer is under heightened credit monitoring but has not "
            "defaulted. Commonly a qualitative SICR input.",
            tag="IFRS9", confidence="Medium",
        ),
        "relationship_manager": Meaning(
            "Relationship Manager",
            "Bank staff member accountable for the customer relationship.",
            tag="PII", confidence="High",
        ),
        "business_unit": Meaning(
            "Business Unit",
            "Internal organisational unit that owns the relationship, used for management "
            "reporting and limit allocation.",
            confidence="High",
        ),
        "group_parent_id": Meaning(
            "Group Parent Customer Identifier",
            "Self-referencing link to the ultimate parent customer, forming the connected-"
            "client group used for large-exposure aggregation.",
            tag="CRD-IV;CRR", confidence="Medium", source="Inferred from naming",
            open_question="Not declared as a foreign key in the DDL despite referencing "
            "customer_id. Recommend adding the constraint; the relationship is inferred here.",
        ),
        "onboarding_date": Meaning(
            "Onboarding Date",
            "Date the customer relationship was established, used for vintage analysis.",
            confidence="High",
        ),
        "last_review_date": Meaning(
            "Last Credit Review Date",
            "Date of the most recent periodic credit review. A stale date is itself a "
            "monitoring exception.",
            confidence="High",
        ),
        "customer_status": Meaning(
            "Customer Status",
            "Lifecycle state of the relationship (for example Active, Dormant, Closed).",
            confidence="High", nullable="NO",
        ),
    },
    "credit_facility": {
        "facility_id": Meaning(
            "Facility Identifier",
            "Unique identifier for an approved credit facility. Primary key.",
            tag="AnaCredit", source="DDL description", nullable="NO",
        ),
        "facility_reference": Meaning(
            "Facility Reference",
            "Human-readable reference used on documentation and in operational systems.",
            confidence="High",
        ),
        "facility_type": Meaning(
            "Facility Type",
            "Product form of the facility (for example Term Loan, Overdraft, Revolving "
            "Credit, Guarantee). Drives credit conversion factor treatment.",
            tag="CRR", nullable="NO",
        ),
        "sub_product": Meaning(
            "Sub-Product",
            "Finer product classification within the facility type, used for pricing and "
            "product-level reporting.",
            confidence="Medium",
        ),
        "reporting_currency": Meaning(
            "Reporting Currency",
            "Currency the facility's amounts are translated into for group reporting.",
            tag="FINREP", confidence="High",
        ),
        "approved_limit": Meaning(
            "Approved Credit Limit",
            "Maximum principal the customer is contractually entitled to draw under the "
            "facility. The denominator for limit utilisation.",
            tag="FINREP;CRR", nullable="NO",
            open_question="Stored as INT64. Confirm minor units versus lost decimal precision.",
        ),
        "drawn_amount": Meaning(
            "Drawn Amount",
            "Principal currently drawn under the facility. Reconciles to the sum of related "
            "exposure balances.",
            tag="FINREP",
        ),
        "undrawn_amount": Meaning(
            "Undrawn Commitment",
            "Approved but undrawn portion. Attracts a credit conversion factor to produce "
            "off-balance-sheet exposure at default.",
            tag="CRR", source="CRR Art. 111",
        ),
        "credit_conversion_factor": Meaning(
            "Credit Conversion Factor",
            "Proportion of the undrawn commitment assumed to be drawn by the time of "
            "default, converting an off-balance-sheet amount into EAD.",
            tag="CRR;BaselIII-IRB", source="CRR Art. 111",
        ),
        "contingent_liability_amt": Meaning(
            "Contingent Liability Amount",
            "Value of contingent obligations such as guarantees and standby letters of "
            "credit under the facility.",
            tag="CRR", confidence="Medium",
        ),
        "base_rate_type": Meaning(
            "Base Rate Type",
            "Reference rate the facility prices off (for example SONIA, EURIBOR, Base Rate).",
            confidence="High",
        ),
        "margin_rate": Meaning(
            "Margin Rate",
            "Contractual spread added to the base rate, expressed as a percentage.",
            confidence="High",
        ),
        "effective_rate": Meaning(
            "Effective Interest Rate",
            "All-in rate currently applying to the facility, being base rate plus margin.",
            confidence="High",
        ),
        "approval_date": Meaning(
            "Approval Date",
            "Date the credit committee or delegated authority approved the facility.",
            confidence="High",
        ),
        "start_date": Meaning(
            "Facility Start Date",
            "Date the facility became available for drawing.",
            confidence="High",
        ),
        "expiry_date": Meaning(
            "Facility Expiry Date",
            "Date the facility ceases to be available and any undrawn commitment lapses.",
            confidence="High",
        ),
        "review_date": Meaning(
            "Next Review Date",
            "Date the facility is next scheduled for credit review.",
            confidence="High",
        ),
        "facility_status": Meaning(
            "Facility Status",
            "Lifecycle state of the facility (for example Active, Expired, Cancelled).",
            confidence="High", nullable="NO",
        ),
        "is_committed": Meaning(
            "Committed Facility Flag",
            "Indicates the bank is contractually obliged to lend up to the limit. "
            "Uncommitted facilities attract a lower credit conversion factor.",
            tag="CRR", source="CRR Art. 111",
        ),
        "is_syndicated": Meaning(
            "Syndicated Facility Flag",
            "Indicates the facility is shared across a lending syndicate, so the bank bears "
            "only its participation share.",
            confidence="High",
        ),
        "syndicate_share_pct": Meaning(
            "Syndicate Share Percentage",
            "The bank's percentage participation in a syndicated facility, applied to gross "
            "amounts to derive the bank's own exposure.",
            confidence="High",
        ),
    },
    "credit_exposure": {
        "exposure_id": Meaning(
            "Exposure Identifier",
            "Unique identifier for a credit exposure. Primary key.",
            tag="AnaCredit", source="DDL description", nullable="NO",
        ),
        "facility_id": Meaning(
            "Facility Identifier",
            "Foreign key to the approved facility this exposure was drawn under. Optional: "
            "exposures acquired through portfolio purchase or migration may have no "
            "originating facility.",
            tag="AnaCredit", source="DDL foreign key constraint", nullable="YES",
            open_question="Nullability is inferred from the reference model, not declared in "
            "the DDL. Confirm that a facility-less exposure is genuinely valid.",
        ),
        "exposure_reference": Meaning(
            "Exposure Reference",
            "Operational account or contract reference for the exposure.",
            confidence="High",
        ),
        "product_type": Meaning(
            "Product Type",
            "Credit product the exposure represents (for example Mortgage, Personal Loan, "
            "Credit Card, Overdraft). Determines the applicable exposure class.",
            tag="AnaCredit", nullable="NO",
        ),
        "product_sub_type": Meaning(
            "Product Sub-Type",
            "Finer product classification, such as fixed versus variable rate mortgage.",
            confidence="Medium",
        ),
        "asset_class": Meaning(
            "Basel Asset Class",
            "Regulatory exposure class (for example Retail Residential Mortgage, Qualifying "
            "Revolving Retail, Corporate) determining the applicable risk-weight function.",
            tag="CRR;BaselIII-IRB", source="CRR Art. 147",
        ),
        "collateral_type": Meaning(
            "Collateral Type",
            "Denormalised summary of the principal collateral type securing the exposure.",
            tag="CRR", confidence="Low", source="Inferred from naming",
            open_question="Duplicates collateral.collateral_type with no foreign key, so the "
            "two can drift. Confirm whether this is a denormalised convenience column and, if "
            "so, which side is authoritative.",
        ),
        "original_amount": Meaning(
            "Original Principal Amount",
            "Principal advanced at origination, the basis for amortisation and vintage "
            "analysis.",
            tag="FINREP",
        ),
        "outstanding_balance": Meaning(
            "Outstanding Principal Balance",
            "Principal currently owed, excluding accrued interest. The gross carrying amount "
            "before impairment allowance.",
            tag="FINREP;IFRS9", nullable="NO",
            open_question="Stored as INT64. Confirm minor units versus lost decimal precision.",
        ),
        "accrued_interest": Meaning(
            "Accrued Interest",
            "Interest earned but not yet received, forming part of the gross carrying amount.",
            tag="FINREP",
        ),
        "undrawn_balance": Meaning(
            "Undrawn Balance",
            "Remaining undrawn amount available on a revolving exposure.",
            tag="CRR",
        ),
        "interest_rate": Meaning(
            "Contractual Interest Rate",
            "Nominal rate currently charged on the exposure.",
            confidence="High",
        ),
        "effective_interest_rate": Meaning(
            "Effective Interest Rate",
            "Rate that discounts estimated future cash flows to the gross carrying amount. "
            "The IFRS 9 discount rate for ECL measurement.",
            tag="IFRS9", source="IFRS 9 §5.4",
        ),
        "origination_date": Meaning(
            "Origination Date",
            "Date the exposure was first recognised. The reference point for assessing "
            "significant increase in credit risk.",
            tag="IFRS9", source="IFRS 9 §5.5.9",
        ),
        "maturity_date": Meaning(
            "Contractual Maturity Date",
            "Date the final contractual payment falls due. Bounds the lifetime ECL horizon.",
            tag="IFRS9;BaselIII-IRB",
        ),
        "first_payment_date": Meaning(
            "First Payment Date",
            "Date the first contractual instalment fell due.",
            confidence="High",
        ),
        "last_payment_date": Meaning(
            "Last Payment Received Date",
            "Date of the most recent payment received, used to corroborate arrears status.",
            confidence="Medium",
        ),
        "stage_change_date": Meaning(
            "IFRS 9 Stage Change Date",
            "Date the exposure last moved between IFRS 9 stages, supporting stage-migration "
            "disclosure.",
            tag="IFRS9",
        ),
        "sicr_flag": Meaning(
            "Significant Increase in Credit Risk Flag",
            "Indicates credit risk has increased significantly since initial recognition, "
            "moving the exposure to Stage 2 and lifetime ECL measurement.",
            tag="IFRS9", source="IFRS 9 §5.5.3",
        ),
        "forbearance_flag": Meaning(
            "Forbearance Flag",
            "Indicates a concession has been granted because of financial difficulty. A "
            "qualitative SICR trigger and a supervisory reporting category in its own right.",
            tag="IFRS9;FINREP", source="EBA ITS on forbearance",
        ),
        "exposure_status": Meaning(
            "Exposure Status",
            "Lifecycle state of the exposure (for example Performing, Non-Performing, "
            "Written Off, Closed).",
            tag="FINREP", nullable="NO",
        ),
        "write_off_date": Meaning(
            "Write-Off Date",
            "Date the gross carrying amount was derecognised because there is no reasonable "
            "expectation of recovery.",
            tag="IFRS9", source="IFRS 9 §5.4.4",
        ),
        "write_off_amount": Meaning(
            "Write-Off Amount",
            "Gross carrying amount derecognised on write-off.",
            tag="IFRS9",
        ),
    },
    "collateral": {
        "collateral_id": Meaning(
            "Collateral Identifier",
            "Unique identifier for a pledged collateral item. Primary key.",
            tag="CRR", source="DDL description", nullable="NO",
        ),
        "collateral_reference": Meaning(
            "Collateral Reference",
            "Operational reference for the collateral item, such as a security document "
            "number.",
            confidence="High",
        ),
        "collateral_type": Meaning(
            "Collateral Type",
            "Nature of the pledged asset (for example Residential Property, Cash Deposit, "
            "Financial Instrument, Guarantee).",
            tag="CRR", nullable="NO",
        ),
        "collateral_sub_type": Meaning(
            "Collateral Sub-Type",
            "Finer classification within the collateral type.",
            confidence="Medium",
        ),
        "basel_collateral_class": Meaning(
            "Basel Collateral Class",
            "Regulatory classification determining whether and how the collateral may reduce "
            "risk-weighted exposure under the credit risk mitigation framework.",
            tag="CRR;BaselIII-IRB", source="CRR Art. 197-200",
        ),
        "eligibility_flag": Meaning(
            "CRM Eligibility Flag",
            "Indicates the collateral meets the regulatory conditions for recognition as "
            "credit risk mitigation. Ineligible collateral has economic but no capital value.",
            tag="CRR", source="CRR Art. 194", nullable="NO",
        ),
        "original_value": Meaning(
            "Original Collateral Value",
            "Appraised value at the time the collateral was first pledged.",
            tag="CRR",
        ),
        "market_value": Meaning(
            "Current Market Value",
            "Most recent appraised or marked value before regulatory haircut. Mandatory: "
            "collateral with no value cannot reduce exposure at default, so a null here "
            "silently overstates capital relief.",
            tag="CRR", nullable="NO",
            open_question="Stored as INT64. Confirm minor units versus lost decimal precision.",
        ),
        "valuation_date": Meaning(
            "Valuation Date",
            "Date of the most recent valuation. A stale valuation may disqualify the "
            "collateral from recognition.",
            tag="CRR", source="CRR Art. 208",
        ),
        "valuation_method": Meaning(
            "Valuation Method",
            "Basis of the valuation (for example Full Appraisal, Desktop, Indexed).",
            tag="CRR", confidence="High",
        ),
        "next_valuation_date": Meaning(
            "Next Valuation Due Date",
            "Date the collateral must next be revalued to remain eligible.",
            tag="CRR", confidence="High",
        ),
        "regulatory_haircut_pct": Meaning(
            "Regulatory Haircut Percentage",
            "Supervisory volatility adjustment applied to market value to reflect price and "
            "currency risk under the financial collateral comprehensive method.",
            tag="CRR", source="CRR Art. 224",
        ),
        "own_estimate_haircut": Meaning(
            "Own-Estimate Haircut",
            "Internally estimated haircut, permitted in place of the supervisory value where "
            "the bank has approval to use own estimates.",
            tag="CRR", source="CRR Art. 225",
        ),
        "adjusted_value": Meaning(
            "Haircut-Adjusted Collateral Value",
            "Collateral value after applying haircuts. The amount that actually reduces "
            "exposure at default in the LGD calculation.",
            tag="CRR;BaselIII-IRB",
        ),
        "country_location": Meaning(
            "Collateral Location Country",
            "Country where the collateral asset is located, governing enforceability and "
            "country risk.",
            tag="CRR", confidence="High",
        ),
        "legal_charge_type": Meaning(
            "Legal Charge Type",
            "Form of security interest held (for example First Charge, Second Charge, "
            "Floating Charge). Ranking determines recovery priority.",
            tag="CRR", confidence="High",
        ),
        "registration_number": Meaning(
            "Charge Registration Number",
            "Registration reference for the security interest at the relevant registry, "
            "evidencing perfection of the charge.",
            confidence="Medium",
        ),
        "collateral_status": Meaning(
            "Collateral Status",
            "Lifecycle state of the pledge (for example Active, Released, Enforced).",
            confidence="High", nullable="NO",
        ),
        "pledge_date": Meaning(
            "Pledge Date",
            "Date the collateral was formally pledged to the bank.",
            confidence="High",
        ),
        "release_date": Meaning(
            "Collateral Release Date",
            "Date the security interest was released back to the customer.",
            confidence="Medium",
            open_question="Typed STRING while every other date column in the warehouse is "
            "DATE. Almost certainly a modelling defect — recommend correcting to DATE and "
            "checking for unparseable values already loaded.",
        ),
    },
    "collateral_allocation": {
        "allocation_id": Meaning(
            "Allocation Identifier",
            "Unique identifier for one collateral-to-exposure allocation. Primary key.",
            tag="CRR", source="DDL description", nullable="NO",
        ),
        "collateral_id": Meaning(
            "Collateral Identifier",
            "Foreign key to the collateral item being allocated.",
            tag="CRR", source="DDL foreign key constraint", nullable="NO",
        ),
        "allocated_value": Meaning(
            "Allocated Collateral Value",
            "Portion of the collateral's adjusted value assigned to this exposure. Allocated "
            "values across an item must not exceed its total adjusted value.",
            tag="CRR;BaselIII-IRB", nullable="NO",
        ),
        "allocation_pct": Meaning(
            "Allocation Percentage",
            "Share of the collateral item apportioned to this exposure, as a percentage.",
            tag="CRR",
        ),
        "seniority_rank": Meaning(
            "Seniority Rank",
            "Priority of this exposure's claim on the collateral. Rank 1 recovers first in "
            "enforcement, which materially changes effective LGD.",
            tag="CRR", confidence="High",
        ),
        "allocation_method": Meaning(
            "Allocation Method",
            "Basis on which the collateral value was apportioned (for example Pro Rata, "
            "Seniority, Manual).",
            confidence="High",
        ),
        "effective_date": Meaning(
            "Allocation Effective Date",
            "Date from which this allocation applies.",
            confidence="High",
        ),
        "expiry_date": Meaning(
            "Allocation Expiry Date",
            "Date the allocation ceases to apply.",
            confidence="High",
        ),
        "is_active": Meaning(
            "Active Allocation Flag",
            "Indicates the allocation is currently in force. Superseded allocations are "
            "retained for audit but must be excluded from capital calculations.",
            tag="CRR", nullable="NO",
        ),
    },
    "risk_assessment": {
        "assessment_id": Meaning(
            "Assessment Identifier",
            "Unique identifier for one risk assessment run. Primary key.",
            tag="BaselIII-IRB", source="DDL description", nullable="NO",
        ),
        "exposure_id": Meaning(
            "Exposure Identifier",
            "Foreign key to the assessed exposure. Optional: customer-level rating "
            "assessments apply to the obligor rather than to any single exposure.",
            tag="BaselIII-IRB", source="DDL foreign key constraint", nullable="YES",
            open_question="Nullability is inferred from the reference model, not declared. "
            "Confirm that customer-level assessments are stored with a null exposure.",
        ),
        "model_id": Meaning(
            "Model Identifier",
            "Identifier of the rating model or scorecard in the model inventory.",
            tag="BaselIII-IRB", confidence="High",
        ),
        "model_name": Meaning(
            "Model Name",
            "Name of the rating model or scorecard that produced the assessment.",
            tag="BaselIII-IRB", nullable="NO",
        ),
        "model_version": Meaning(
            "Model Version",
            "Version of the model used, required to reproduce a historical assessment and "
            "for model-risk governance.",
            tag="BaselIII-IRB;SS1/23",
        ),
        "model_type": Meaning(
            "Model Type",
            "Category of model applied (for example Application Scorecard, Behavioural, "
            "Expert Judgement, Slotting).",
            tag="BaselIII-IRB", confidence="High",
        ),
        "assessment_type": Meaning(
            "Assessment Type",
            "Trigger for the assessment (for example Origination, Annual Review, Ad Hoc, "
            "Watchlist).",
            confidence="High",
        ),
        "rating_grade": Meaning(
            "Internal Rating Grade",
            "Grade assigned on the bank's internal masterscale as a result of this "
            "assessment.",
            tag="BaselIII-IRB", nullable="NO",
        ),
        "rating_score": Meaning(
            "Rating Score",
            "Raw numeric model output before mapping to a rating grade.",
            tag="BaselIII-IRB", confidence="High",
        ),
        "pd_point_estimate": Meaning(
            "Probability of Default — Point Estimate",
            "Modelled probability that the obligor defaults within one year. The central "
            "IRB risk parameter.",
            tag="BaselIII-IRB", source="CRR Art. 160", nullable="NO",
        ),
        "pd_lower_bound": Meaning(
            "PD Confidence Interval — Lower Bound",
            "Lower bound of the confidence interval around the PD estimate, evidencing "
            "estimation uncertainty.",
            tag="BaselIII-IRB", confidence="Medium",
        ),
        "pd_upper_bound": Meaning(
            "PD Confidence Interval — Upper Bound",
            "Upper bound of the confidence interval around the PD estimate.",
            tag="BaselIII-IRB", confidence="Medium",
        ),
        "pd_through_the_cycle": Meaning(
            "Through-the-Cycle PD",
            "PD averaged across an economic cycle, removing cyclical variation. Used for "
            "regulatory capital so requirements do not swing with the cycle.",
            tag="BaselIII-IRB", source="CRR Art. 180",
        ),
        "pd_point_in_time": Meaning(
            "Point-in-Time PD",
            "PD reflecting current economic conditions. The IFRS 9 basis, in contrast to the "
            "through-the-cycle estimate used for capital.",
            tag="IFRS9", source="IFRS 9 §5.5.17",
        ),
        "assessed_by": Meaning(
            "Assessed By",
            "Analyst or automated process that performed the assessment.",
            tag="PII", confidence="High",
        ),
        "approved_by": Meaning(
            "Approved By",
            "Approver of the assessment, evidencing four-eyes control over rating decisions.",
            tag="PII;SS1/23", confidence="High",
        ),
        "assessment_date": Meaning(
            "Assessment Date",
            "Date the assessment was performed.",
            confidence="High", nullable="NO",
        ),
        "valid_from": Meaning(
            "Valid From Date",
            "Start of the period this assessment is effective. With valid_to, forms the "
            "bi-temporal window for point-in-time rating reconstruction.",
            tag="BaselIII-IRB", nullable="NO",
        ),
        "valid_to": Meaning(
            "Valid To Date",
            "End of the period this assessment is effective. An open end date marks the "
            "currently effective assessment.",
            tag="BaselIII-IRB",
        ),
        "override_flag": Meaning(
            "Rating Override Flag",
            "Indicates the model output was overridden by human judgement. Override rates "
            "are a supervised model-performance metric.",
            tag="BaselIII-IRB;SS1/23", source="CRR Art. 172",
        ),
        "override_reason": Meaning(
            "Override Reason",
            "Documented justification for overriding the model output.",
            tag="SS1/23", confidence="High",
        ),
    },
    "risk_metric_snapshot": {
        "metric_id": Meaning(
            "Metric Snapshot Identifier",
            "Unique identifier for one exposure's risk metrics at one reporting date. "
            "Primary key.",
            tag="BaselIII-IRB", source="DDL description", nullable="NO",
        ),
        "pd_value": Meaning(
            "Probability of Default",
            "PD applied in this calculation run, expressed as a decimal probability.",
            tag="BaselIII-IRB", source="CRR Art. 160", nullable="NO",
        ),
        "pd_type": Meaning(
            "PD Type",
            "Whether the PD applied is through-the-cycle (capital) or point-in-time "
            "(IFRS 9). Determines which framework the row supports.",
            tag="BaselIII-IRB;IFRS9", confidence="High",
        ),
        "lgd_value": Meaning(
            "Loss Given Default",
            "Proportion of exposure expected to be lost if default occurs, after recoveries "
            "and collateral realisation.",
            tag="BaselIII-IRB", source="CRR Art. 161", nullable="NO",
        ),
        "lgd_type": Meaning(
            "LGD Type",
            "Basis of the LGD estimate (for example Downturn, Best Estimate). Downturn LGD "
            "is required for regulatory capital.",
            tag="BaselIII-IRB", source="CRR Art. 181", confidence="High",
        ),
        "ead_value": Meaning(
            "Exposure at Default",
            "Expected gross exposure at the moment of default, including undrawn amounts "
            "converted at the credit conversion factor.",
            tag="BaselIII-IRB", source="CRR Art. 166", nullable="NO",
        ),
        "maturity_years": Meaning(
            "Effective Maturity",
            "Effective maturity in years used in the IRB risk-weight function. Longer "
            "maturity increases the capital requirement.",
            tag="BaselIII-IRB", source="CRR Art. 162",
        ),
        "ecl_applied": Meaning(
            "Expected Credit Loss Applied",
            "The ECL actually recognised for this exposure at this reporting date — the "
            "12-month or lifetime figure, selected by IFRS 9 stage.",
            tag="IFRS9", nullable="NO",
        ),
        "discount_rate": Meaning(
            "Discount Rate",
            "Rate used to discount expected cash shortfalls to present value in the ECL "
            "calculation, normally the effective interest rate.",
            tag="IFRS9", source="IFRS 9 §5.5.17",
        ),
        "rwa_amount": Meaning(
            "Risk-Weighted Asset Amount",
            "Exposure multiplied by its risk weight. The denominator of the regulatory "
            "capital ratios.",
            tag="BaselIII-IRB;COREP", source="CRR Art. 153", nullable="NO",
        ),
        "capital_requirement": Meaning(
            "Capital Requirement",
            "Regulatory capital that must be held against this exposure, being 8% of the "
            "risk-weighted amount before buffers.",
            tag="COREP;CRR", source="CRR Art. 92",
        ),
        "risk_weight_pct": Meaning(
            "Risk Weight Percentage",
            "Risk weight applied to the exposure, derived from the IRB formula or the "
            "standardised table.",
            tag="BaselIII-IRB;COREP",
        ),
        "approach": Meaning(
            "Capital Calculation Approach",
            "Regulatory approach used (Standardised, Foundation IRB, or Advanced IRB). "
            "Determines which parameters the bank estimates itself.",
            tag="CRR;BaselIII-IRB", source="CRR Art. 143", nullable="NO",
        ),
        "pd_model_version": Meaning(
            "PD Model Version",
            "Version of the PD model used in this run, for reproducibility and model-risk "
            "governance.",
            tag="SS1/23", confidence="High",
        ),
        "lgd_model_version": Meaning(
            "LGD Model Version",
            "Version of the LGD model used in this run.",
            tag="SS1/23", confidence="High",
        ),
        "calculation_run_id": Meaning(
            "Calculation Run Identifier",
            "Identifier of the batch that produced this snapshot, allowing a full reporting "
            "run to be reproduced or backed out.",
            tag="BCBS239", confidence="High",
        ),
    },
    "credit_event": {
        "event_id": Meaning(
            "Event Identifier",
            "Unique identifier for a credit event. Primary key.",
            tag="IFRS9", source="DDL description", nullable="NO",
        ),
        "exposure_id": Meaning(
            "Exposure Identifier",
            "Foreign key to the affected exposure. Optional: customer-level events such as "
            "bankruptcy or watchlist entry are not tied to a single exposure.",
            tag="AnaCredit", source="DDL foreign key constraint", nullable="YES",
            open_question="Nullability is inferred from the reference model, not declared. "
            "Confirm customer-level events are stored with a null exposure.",
        ),
        "event_type": Meaning(
            "Event Type",
            "Nature of the credit event (for example Default, Delinquency, Restructuring, "
            "Watchlist Entry, Cure).",
            tag="IFRS9;BaselIII-IRB", source="DDL description", nullable="NO",
        ),
        "restructure_type": Meaning(
            "Restructure Type",
            "Form of concession granted where the event is a restructuring (for example "
            "Payment Holiday, Term Extension, Rate Reduction).",
            tag="IFRS9;FINREP", confidence="High",
        ),
        "default_definition": Meaning(
            "Default Definition Applied",
            "Which definition of default triggered the event — days-past-due backstop or "
            "unlikeliness to pay. Material for default-rate comparability.",
            tag="BaselIII-IRB", source="CRR Art. 178",
        ),
        "event_date": Meaning(
            "Event Date",
            "Date the credit event occurred.",
            tag="IFRS9", nullable="NO",
        ),
        "identification_date": Meaning(
            "Identification Date",
            "Date the bank identified the event, which may lag the event date. The gap is a "
            "credit-monitoring effectiveness measure.",
            confidence="Medium",
        ),
        "resolution_date": Meaning(
            "Resolution Date",
            "Date the event was resolved, whether by cure, write-off, or closure. Open "
            "events have no resolution date.",
            tag="IFRS9",
        ),
        "past_due_amount": Meaning(
            "Past Due Amount",
            "Contractual amount overdue at the time of the event. Assessed against the "
            "materiality threshold before default is triggered.",
            tag="BaselIII-IRB", source="CRR Art. 178",
        ),
        "exposure_at_event": Meaning(
            "Exposure at Event",
            "Outstanding exposure captured at the moment of the event, preserving the "
            "balance at default for loss-rate calibration.",
            tag="BaselIII-IRB",
        ),
        "concession_flag": Meaning(
            "Concession Flag",
            "Indicates a concession was granted that the bank would not otherwise have "
            "considered. Combined with financial difficulty, this defines forbearance.",
            tag="IFRS9;FINREP", source="EBA ITS on forbearance",
        ),
        "recovery_amount": Meaning(
            "Recovery Amount",
            "Amounts recovered following the event, including collateral realisation. Feeds "
            "LGD calibration.",
            tag="BaselIII-IRB",
        ),
        "loss_amount": Meaning(
            "Loss Amount",
            "Economic loss realised after recoveries and workout costs. The observed "
            "outcome LGD models are validated against.",
            tag="BaselIII-IRB", source="CRR Art. 5(2)",
        ),
        "event_status": Meaning(
            "Event Status",
            "Lifecycle state of the event (for example Open, Resolved, Cured).",
            confidence="High", nullable="NO",
        ),
    },
}
