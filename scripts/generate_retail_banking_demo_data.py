#!/usr/bin/env python3
"""Generate synthetic retail-banking demo CSV dataset matching backend/data/ddl/retail_banking.sql.

Generates 7 tables:
  1. customer.csv
  2. account.csv
  3. card.csv
  4. transaction.csv
  5. payment_wire.csv
  6. overdraft_limit.csv
  7. aml_alert.csv
"""

from __future__ import annotations

import csv
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "backend" / "data" / "demo" / "retail_banking"

SEED = 20260727
RNG = random.Random(SEED)

FIRST_NAMES = ["James", "Mary", "John", "Patricia", "Robert", "Jennifer", "Michael", "Linda", "David", "Elizabeth", "Priya", "Marcus", "Tom", "Elena", "Lucas", "Siddharth", "Aisha", "Kenji", "Chloe", "Mateo"]
LAST_NAMES = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez", "Okafor", "Bennett", "Chen", "Patel", "Müller", "Novak", "Kowalski", "Silva", "Kim", "Taylor"]
SEGMENTS = ["Mass Retail", "Affluent", "Private Banking", "SME"]
KYC_STATUSES = ["VERIFIED", "VERIFIED", "VERIFIED", "VERIFIED", "PENDING"]
RISK_RATINGS = ["LOW", "LOW", "LOW", "MEDIUM", "HIGH"]
CITIZENSHIPS = ["US", "GB", "DE", "FR", "CA", "IN", "AU", "SG"]

ACCOUNT_TYPES = ["CHECKING", "SAVINGS", "CHECKING", "CHECKING", "CD"]
ACCOUNT_STATUSES = ["OPEN", "OPEN", "OPEN", "OPEN", "DORMANT"]
CURRENCIES = ["USD", "EUR", "GBP"]

CARD_TYPES = ["DEBIT", "DEBIT", "CREDIT"]
CARD_BRANDS = ["VISA", "MASTERCARD"]
CARD_STATUSES = ["ACTIVE", "ACTIVE", "ACTIVE", "EXPIRED"]

TXN_TYPES = ["POS_PURCHASE", "ATM_WITHDRAWAL", "DIRECT_DEBIT", "WIRE_TRANSFER", "ONLINE_PURCHASE"]
MERCHANTS = [
    ("Amazon", "5969"),
    ("Starbucks", "5814"),
    ("Uber", "4121"),
    ("Target", "5311"),
    ("Walmart", "5411"),
    ("Shell Gas", "5541"),
    ("Apple Store", "5732"),
]
CHANNELS = ["MOBILE", "ONLINE", "POS", "ATM"]
WIRE_STATUSES = ["COMPLETED", "COMPLETED", "PROCESSING"]
CLEARING_SYSTEMS = ["SEPA_INST", "SWIFT_GPI", "FEDWIRE", "ACH"]


def iso_stamp(d: date, hour: int = 12) -> str:
    dt = datetime(d.year, d.month, d.day, hour, 0, 0, tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def generate():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    base_date = date(2025, 1, 15)

    # 1. customer.csv
    customers = []
    for i in range(1, 501):
        cid = f"CUST{i:07d}"
        fn = RNG.choice(FIRST_NAMES)
        ln = RNG.choice(LAST_NAMES)
        dob = date(1960 + RNG.randint(0, 40), RNG.randint(1, 12), RNG.randint(1, 28))
        created = base_date - timedelta(days=RNG.randint(100, 2000))
        customers.append({
            "customer_id": cid,
            "tax_identifier": f"TAX-{RNG.randint(100000, 999999)}-{i:02d}",
            "first_name": fn,
            "last_name": ln,
            "date_of_birth": dob.isoformat(),
            "customer_segment": RNG.choice(SEGMENTS),
            "kyc_status": RNG.choice(KYC_STATUSES),
            "kyc_verified_at": iso_stamp(created + timedelta(days=1)),
            "risk_rating": RNG.choice(RISK_RATINGS),
            "citizenship": RNG.choice(CITIZENSHIPS),
            "is_active": "true",
            "created_at": iso_stamp(created),
            "updated_at": iso_stamp(base_date),
            "source_system": "CORE_BANKING",
        })

    with (OUT_DIR / "customer.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(customers[0].keys()))
        w.writeheader()
        w.writerows(customers)

    # 2. account.csv
    accounts = []
    acc_counter = 1
    for cust in customers:
        # Each customer has 1 to 3 accounts
        n_acc = RNG.randint(1, 3)
        for _ in range(n_acc):
            aid = f"ACC{acc_counter:07d}"
            acc_counter += 1
            curr = RNG.choice(CURRENCIES)
            opened = date.fromisoformat(cust["created_at"][:10]) + timedelta(days=RNG.randint(0, 30))
            bal = RNG.randint(50000, 5000000)  # in minor units ($500 to $50,000)
            accounts.append({
                "account_id": aid,
                "customer_id": cust["customer_id"],
                "account_number": f"GB89BARC2020{acc_counter:08d}",
                "account_type": RNG.choice(ACCOUNT_TYPES),
                "account_status": RNG.choice(ACCOUNT_STATUSES),
                "currency": curr,
                "current_balance": str(bal),
                "available_balance": str(bal),
                "interest_rate": f"{RNG.uniform(0.01, 0.05):.4f}",
                "opened_date": opened.isoformat(),
                "closed_date": "",
                "branch_code": f"BR{RNG.randint(1, 20):03d}",
                "created_at": iso_stamp(opened),
                "updated_at": iso_stamp(base_date),
                "source_system": "CORE_BANKING",
            })

    with (OUT_DIR / "account.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(accounts[0].keys()))
        w.writeheader()
        w.writerows(accounts)

    # 3. card.csv
    cards = []
    card_counter = 1
    for acc in accounts:
        if acc["account_type"] in ("CHECKING", "SAVINGS") and RNG.random() < 0.75:
            crd_id = f"CRD{card_counter:07d}"
            card_counter += 1
            issued = date.fromisoformat(acc["opened_date"]) + timedelta(days=RNG.randint(1, 10))
            cards.append({
                "card_id": crd_id,
                "account_id": acc["account_id"],
                "customer_id": acc["customer_id"],
                "card_number_masked": f"4111XXXXXX{RNG.randint(1000, 9999)}",
                "card_type": RNG.choice(CARD_TYPES),
                "card_brand": RNG.choice(CARD_BRANDS),
                "card_status": RNG.choice(CARD_STATUSES),
                "daily_withdrawal_limit": "100000",
                "daily_pos_limit": "500000",
                "expiry_date": (issued + timedelta(days=1460)).isoformat(),
                "issued_date": issued.isoformat(),
                "is_contactless": "true",
                "created_at": iso_stamp(issued),
                "source_system": "CARD_SERVICE",
            })

    with (OUT_DIR / "card.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cards[0].keys()))
        w.writeheader()
        w.writerows(cards)

    # 4. transaction.csv
    transactions = []
    txn_counter = 1
    # Create card lookup by account_id
    cards_by_acc = {}
    for c in cards:
        cards_by_acc.setdefault(c["account_id"], []).append(c)

    for acc in accounts:
        n_txns = RNG.randint(2, 6)
        acc_cards = cards_by_acc.get(acc["account_id"], [])
        for _ in range(n_txns):
            tx_id = f"TXN{txn_counter:07d}"
            txn_counter += 1
            card_item = RNG.choice(acc_cards) if acc_cards and RNG.random() < 0.6 else None
            merch, mcc = RNG.choice(MERCHANTS)
            tx_date = date.fromisoformat(acc["opened_date"]) + timedelta(days=RNG.randint(1, 100))
            amt = RNG.randint(500, 150000)
            transactions.append({
                "transaction_id": tx_id,
                "account_id": acc["account_id"],
                "card_id": card_item["card_id"] if card_item else "",
                "transaction_timestamp": iso_stamp(tx_date, hour=RNG.randint(8, 20)),
                "transaction_type": RNG.choice(TXN_TYPES),
                "transaction_amount": str(amt),
                "currency": acc["currency"],
                "merchant_name": merch,
                "merchant_category_code": mcc,
                "transaction_channel": RNG.choice(CHANNELS),
                "posting_date": tx_date.isoformat(),
                "fee_amount": "0",
                "is_settled": "true",
                "created_at": iso_stamp(tx_date),
                "source_system": "CORE_BANKING",
            })

    with (OUT_DIR / "transaction.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(transactions[0].keys()))
        w.writeheader()
        w.writerows(transactions)

    # 5. payment_wire.csv
    wires = []
    wire_counter = 1
    wire_txns = [t for t in transactions if t["transaction_type"] == "WIRE_TRANSFER"]
    for t in wire_txns:
        wid = f"WIRE{wire_counter:06d}"
        wire_counter += 1
        wires.append({
            "wire_id": wid,
            "transaction_id": t["transaction_id"],
            "sender_account_id": t["account_id"],
            "beneficiary_name": f"{RNG.choice(FIRST_NAMES)} {RNG.choice(LAST_NAMES)}",
            "beneficiary_iban_account": f"DE8937040044{RNG.randint(1000000000, 9999999999)}",
            "beneficiary_bic_swift": "DBEKDE33XXX",
            "transfer_amount": t["transaction_amount"],
            "currency": t["currency"],
            "payment_reference": f"INV-{wire_counter:04d}",
            "wire_status": RNG.choice(WIRE_STATUSES),
            "clearing_system": RNG.choice(CLEARING_SYSTEMS),
            "execution_date": t["posting_date"],
            "created_at": t["created_at"],
            "source_system": "PAYMENT_GATEWAY",
        })

    with (OUT_DIR / "payment_wire.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(wires[0].keys()))
        w.writeheader()
        w.writerows(wires)

    # 6. overdraft_limit.csv
    overdrafts = []
    ovr_counter = 1
    for acc in accounts:
        if acc["account_type"] == "CHECKING" and RNG.random() < 0.4:
            oid = f"OVR{ovr_counter:07d}"
            ovr_counter += 1
            eff = date.fromisoformat(acc["opened_date"])
            overdrafts.append({
                "overdraft_id": oid,
                "account_id": acc["account_id"],
                "approved_limit": str(RNG.choice([50000, 100000, 250000, 500000])),
                "overdraft_interest_rate": f"{RNG.uniform(0.06, 0.12):.4f}",
                "collateralized_flag": "false",
                "facility_status": "ACTIVE",
                "effective_date": eff.isoformat(),
                "review_date": (eff + timedelta(days=365)).isoformat(),
                "created_at": iso_stamp(eff),
                "source_system": "CORE_BANKING",
            })

    with (OUT_DIR / "overdraft_limit.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(overdrafts[0].keys()))
        w.writeheader()
        w.writerows(overdrafts)

    # 7. aml_alert.csv
    alerts = []
    alt_counter = 1
    for cust in customers:
        if cust["risk_rating"] in ("MEDIUM", "HIGH") and RNG.random() < 0.5:
            aid = f"ALT{alt_counter:07d}"
            alt_counter += 1
            cust_txns = [t for t in transactions if t["account_id"] in [a["account_id"] for a in accounts if a["customer_id"] == cust["customer_id"]]]
            tx = RNG.choice(cust_txns) if cust_txns else None
            flagged = date.fromisoformat(cust["created_at"][:10]) + timedelta(days=RNG.randint(30, 200))
            alerts.append({
                "alert_id": aid,
                "customer_id": cust["customer_id"],
                "transaction_id": tx["transaction_id"] if tx else "",
                "alert_type": RNG.choice(["STRUCTURING", "RAPID_MOVEMENT", "HIGH_RISK_COUNTRY"]),
                "risk_score": str(RNG.randint(65, 98)),
                "alert_status": RNG.choice(["NEW", "UNDER_REVIEW", "CLOSED_FALSE_POSITIVE"]),
                "investigator_notes": "Automated monitoring rule trigger.",
                "flagged_at": iso_stamp(flagged),
                "resolved_at": "",
                "created_at": iso_stamp(flagged),
                "source_system": "AML_MONITORING",
            })

    with (OUT_DIR / "aml_alert.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(alerts[0].keys()))
        w.writeheader()
        w.writerows(alerts)

    print(f"Generated retail_banking CSV dataset in {OUT_DIR}:")
    print(f"  customer.csv        : {len(customers)} rows")
    print(f"  account.csv         : {len(accounts)} rows")
    print(f"  card.csv            : {len(cards)} rows")
    print(f"  transaction.csv     : {len(transactions)} rows")
    print(f"  payment_wire.csv    : {len(wires)} rows")
    print(f"  overdraft_limit.csv : {len(overdrafts)} rows")
    print(f"  aml_alert.csv       : {len(alerts)} rows")


if __name__ == "__main__":
    generate()
