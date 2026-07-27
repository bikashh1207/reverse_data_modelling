"""Curated business meaning for the Retail Banking & Payments warehouse."""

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


ENTITIES: dict[str, tuple[str, str, str]] = {
    "customer": (
        "Customer Profile",
        "Party Management",
        "Individual or corporate retail banking customer onboarded for deposit and payment services.",
    ),
    "account": (
        "Deposit Account",
        "Account Management",
        "Core deposit or checking account maintaining ledger balances and interest accruals.",
    ),
    "card": (
        "Payment Card",
        "Cards & Payments",
        "Debit or credit card instrument issued to a customer and tied to a deposit account.",
    ),
    "transaction": (
        "Account Transaction",
        "Ledger & Settlement",
        "Financial transaction or posting recorded on a deposit account or payment card.",
    ),
    "payment_wire": (
        "Wire Transfer",
        "Interbank Payments",
        "Electronic interbank funds transfer processed through SEPA, SWIFT, or domestic clearing.",
    ),
    "overdraft_limit": (
        "Overdraft Facility",
        "Lending & Overdrafts",
        "Pre-approved credit line allowing account balances to drop below zero up to a set limit.",
    ),
    "aml_alert": (
        "AML Alert",
        "Financial Crime & Compliance",
        "Anti-Money Laundering or fraud monitoring rule detection flagged for compliance review.",
    ),
}


COMMON: dict[str, Meaning] = {
    "created_at": Meaning(
        "Record Created Timestamp",
        "Technical audit timestamp for when the row was first written to the warehouse.",
        confidence="High",
        nullable="YES",
    ),
    "updated_at": Meaning(
        "Record Updated Timestamp",
        "Technical audit timestamp for the most recent change to the row.",
        confidence="High",
        nullable="YES",
    ),
    "source_system": Meaning(
        "Source System",
        "Identifier of originating operational system (e.g. Core Banking System, Payment Gateway).",
        tag="BCBS239",
        confidence="High",
        nullable="YES",
    ),
    "currency": Meaning(
        "Currency Code",
        "ISO 4217 currency code for monetary amounts on this record.",
        tag="FINREP",
        confidence="High",
        nullable="YES",
    ),
}


COLUMNS: dict[str, dict[str, Meaning]] = {
    "customer": {
        "customer_id": Meaning(
            "Customer Identifier",
            "Unique primary key identifying a retail banking customer.",
            tag="KYC",
            source="DDL description",
            nullable="NO",
        ),
        "tax_identifier": Meaning(
            "Taxpayer Identification Number",
            "Government-issued tax identification number for regulatory reporting (e.g. FATCA/CRS).",
            tag="FATCA",
        ),
        "first_name": Meaning(
            "Legal First Name",
            "First/given name of the account holder.",
        ),
        "last_name": Meaning(
            "Legal Surname",
            "Last/family name of the account holder.",
        ),
        "date_of_birth": Meaning(
            "Date of Birth",
            "Birth date of individual customer used for KYC verification.",
            tag="KYC",
        ),
        "customer_segment": Meaning(
            "Customer Segment",
            "Classification of customer relationship (e.g., Mass Retail, Premium, Private Banking).",
        ),
        "kyc_status": Meaning(
            "KYC Verification Status",
            "Know Your Customer compliance state (e.g., Verified, Pending, Expired).",
            tag="AML/KYC",
            nullable="NO",
        ),
        "kyc_verified_at": Meaning(
            "KYC Verification Date",
            "Timestamp when customer identity documents were last verified.",
            tag="AML/KYC",
        ),
        "risk_rating": Meaning(
            "Customer Risk Rating",
            "Compliance risk tier (e.g. Low, Medium, High) assigned by AML scoring.",
            tag="AML",
        ),
        "citizenship": Meaning(
            "Country of Citizenship",
            "ISO 2-character country code of customer citizenship.",
            tag="CRS",
        ),
        "is_active": Meaning(
            "Active Customer Flag",
            "Indicates whether the customer relationship is currently active.",
            nullable="NO",
        ),
    },
    "account": {
        "account_id": Meaning(
            "Account Identifier",
            "Unique primary key for deposit/checking account.",
            source="DDL description",
            nullable="NO",
        ),
        "customer_id": Meaning(
            "Customer Identifier",
            "Foreign key to the customer owning this account.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "account_number": Meaning(
            "Account Number / IBAN",
            "Public account number or IBAN assigned to the account.",
            nullable="NO",
        ),
        "account_type": Meaning(
            "Account Category",
            "Product category of account (e.g. Checking, Savings, Fixed Deposit).",
            nullable="NO",
        ),
        "account_status": Meaning(
            "Account Status",
            "Current operational state (e.g., Open, Dormant, Frozen, Closed).",
            nullable="NO",
        ),
        "current_balance": Meaning(
            "Current Book Balance",
            "Total ledger balance in minor units (cents).",
            tag="FINREP",
            nullable="NO",
        ),
        "available_balance": Meaning(
            "Available Funds",
            "Funds available for withdrawal including overdraft and pending holds.",
            nullable="NO",
        ),
        "interest_rate": Meaning(
            "Annual Interest Rate",
            "Percentage interest rate applied to deposit balance.",
        ),
        "opened_date": Meaning(
            "Account Opening Date",
            "Date account was opened.",
            nullable="NO",
        ),
        "closed_date": Meaning(
            "Account Closure Date",
            "Date account was closed, if applicable.",
        ),
        "branch_code": Meaning(
            "Servicing Branch Code",
            "Identifier of servicing bank branch.",
        ),
    },
    "card": {
        "card_id": Meaning(
            "Payment Card Identifier",
            "Unique primary key for card record.",
            source="DDL description",
            nullable="NO",
        ),
        "account_id": Meaning(
            "Linked Account Identifier",
            "Foreign key referencing the linked deposit account.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "customer_id": Meaning(
            "Cardholder Customer Identifier",
            "Foreign key to customer to whom card was issued.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "card_number_masked": Meaning(
            "Masked Card Number (PAN)",
            "PCI-compliant masked Primary Account Number (e.g. 4111XXXXXX1111).",
            tag="PCI-DSS",
            nullable="NO",
        ),
        "card_type": Meaning(
            "Card Type",
            "Instrument type (e.g., Debit, Credit, Prepaid).",
            nullable="NO",
        ),
        "card_brand": Meaning(
            "Payment Network Brand",
            "Card network scheme (e.g., Visa, Mastercard, AMEX).",
        ),
        "card_status": Meaning(
            "Card Operational Status",
            "State of card (e.g., Active, Blocked, Expired, Stolen).",
            nullable="NO",
        ),
        "daily_withdrawal_limit": Meaning(
            "Daily ATM Cash Withdrawal Limit",
            "Maximum cash withdrawal amount per day in minor units.",
        ),
        "daily_pos_limit": Meaning(
            "Daily Merchant POS Spending Limit",
            "Maximum point-of-sale spending limit per day in minor units.",
        ),
        "expiry_date": Meaning(
            "Card Expiration Date",
            "Date card expires.",
            nullable="NO",
        ),
        "issued_date": Meaning(
            "Card Issue Date",
            "Date card was printed and dispatched.",
        ),
        "is_contactless": Meaning(
            "Contactless Enabled Flag",
            "Indicates if card supports NFC contactless payments.",
            nullable="NO",
        ),
    },
    "transaction": {
        "transaction_id": Meaning(
            "Transaction Identifier",
            "Unique primary key for transaction ledger entry.",
            source="DDL description",
            nullable="NO",
        ),
        "account_id": Meaning(
            "Account Identifier",
            "Foreign key to account affected by transaction.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "card_id": Meaning(
            "Payment Card Identifier",
            "Foreign key to card used for transaction, if applicable.",
            source="DDL foreign key constraint",
        ),
        "transaction_timestamp": Meaning(
            "Transaction Execution Timestamp",
            "Timestamp when transaction was authorized or initiated.",
            nullable="NO",
        ),
        "transaction_type": Meaning(
            "Transaction Code / Type",
            "Type of movement (e.g., ATM Withdrawal, POS Purchase, Direct Debit, Transfer).",
            nullable="NO",
        ),
        "transaction_amount": Meaning(
            "Transaction Amount",
            "Monetary value of transaction in minor units (cents).",
            nullable="NO",
        ),
        "merchant_name": Meaning(
            "Merchant Name",
            "Trading name of acquiring merchant for card transactions.",
        ),
        "merchant_category_code": Meaning(
            "Merchant Category Code (MCC)",
            "4-digit ISO 18245 code classifying merchant business type.",
            tag="PCI",
        ),
        "transaction_channel": Meaning(
            "Channel",
            "Initiation channel (e.g. Mobile App, Online Banking, ATM, Branch).",
        ),
        "posting_date": Meaning(
            "General Ledger Posting Date",
            "Date transaction cleared and posted to account balance.",
            nullable="NO",
        ),
        "fee_amount": Meaning(
            "Service Fee Charged",
            "Fee charged for transaction execution in minor units.",
        ),
        "is_settled": Meaning(
            "Settled Status Flag",
            "Indicates if funds have cleared and settled across networks.",
            nullable="NO",
        ),
    },
    "payment_wire": {
        "wire_id": Meaning(
            "Wire Transfer Identifier",
            "Unique primary key for interbank wire transfer.",
            source="DDL description",
            nullable="NO",
        ),
        "transaction_id": Meaning(
            "Transaction Identifier",
            "Foreign key referencing ledger transaction for this wire.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "sender_account_id": Meaning(
            "Sender Account Identifier",
            "Foreign key referencing account sending funds.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "beneficiary_name": Meaning(
            "Beneficiary Name",
            "Name of receiving individual or business.",
            tag="SWIFT",
            nullable="NO",
        ),
        "beneficiary_iban_account": Meaning(
            "Beneficiary Account / IBAN",
            "Destination account number or IBAN.",
            tag="SEPA",
            nullable="NO",
        ),
        "beneficiary_bic_swift": Meaning(
            "Beneficiary SWIFT/BIC",
            "BIC bank identifier code of receiving financial institution.",
            tag="SWIFT",
        ),
        "transfer_amount": Meaning(
            "Wire Amount",
            "Transferred monetary amount in minor units.",
            nullable="NO",
        ),
        "payment_reference": Meaning(
            "Remittance Reference",
            "Message or reference code passed to beneficiary.",
        ),
        "wire_status": Meaning(
            "Wire Transfer Status",
            "Status of transfer (e.g., Submitted, Processing, Completed, Rejected).",
            nullable="NO",
        ),
        "clearing_system": Meaning(
            "Clearing Network",
            "Clearing system used (e.g. SEPA Inst, FedWire, SWIFT GPI, ACH).",
            nullable="NO",
        ),
        "execution_date": Meaning(
            "Payment Value Date",
            "Value date when funds become available to beneficiary.",
            nullable="NO",
        ),
    },
    "overdraft_limit": {
        "overdraft_id": Meaning(
            "Overdraft Facility Identifier",
            "Unique primary key for overdraft facility.",
            source="DDL description",
            nullable="NO",
        ),
        "account_id": Meaning(
            "Account Identifier",
            "Foreign key to account granted the overdraft line.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "approved_limit": Meaning(
            "Approved Overdraft Limit",
            "Maximum negative balance allowed on account in minor units.",
            tag="CRR",
            nullable="NO",
        ),
        "overdraft_interest_rate": Meaning(
            "Overdraft Interest Rate",
            "Annual interest rate charged on overdrawn balance.",
        ),
        "collateralized_flag": Meaning(
            "Secured Overdraft Flag",
            "Indicates if facility is secured by collateral or deposit lien.",
            nullable="NO",
        ),
        "facility_status": Meaning(
            "Facility Status",
            "Status of facility (e.g., Active, Suspended, Cancelled).",
            nullable="NO",
        ),
        "effective_date": Meaning(
            "Facility Start Date",
            "Date overdraft facility became effective.",
            nullable="NO",
        ),
        "review_date": Meaning(
            "Next Annual Review Date",
            "Scheduled date for annual credit limit review.",
        ),
    },
    "aml_alert": {
        "alert_id": Meaning(
            "AML Detection Alert Identifier",
            "Unique primary key for transaction monitoring alert.",
            source="DDL description",
            nullable="NO",
        ),
        "customer_id": Meaning(
            "Subject Customer Identifier",
            "Foreign key to customer flagged by alert rule.",
            source="DDL foreign key constraint",
            nullable="NO",
        ),
        "transaction_id": Meaning(
            "Flagged Transaction Identifier",
            "Foreign key to transaction triggering rule, if applicable.",
            source="DDL foreign key constraint",
        ),
        "alert_type": Meaning(
            "Rule / Pattern Type",
            "Category of suspicious activity (e.g., Structuring, Rapid Movement, High Risk Country).",
            tag="AML",
            nullable="NO",
        ),
        "risk_score": Meaning(
            "Automated Risk Score",
            "Numeric score (0-100) computed by transaction monitoring engine.",
            tag="AML",
            nullable="NO",
        ),
        "alert_status": Meaning(
            "Compliance Alert Status",
            "Status in workflow (e.g., New, Under Review, Escalated, Closed SAR, Closed False Positive).",
            tag="AML",
            nullable="NO",
        ),
        "investigator_notes": Meaning(
            "Analyst Notes",
            "Prose summary entered by compliance officer.",
        ),
        "flagged_at": Meaning(
            "Alert Trigger Timestamp",
            "Timestamp when monitoring engine triggered alert.",
            nullable="NO",
        ),
        "resolved_at": Meaning(
            "Case Resolution Timestamp",
            "Timestamp when compliance investigation was finalized.",
        ),
    },
}
