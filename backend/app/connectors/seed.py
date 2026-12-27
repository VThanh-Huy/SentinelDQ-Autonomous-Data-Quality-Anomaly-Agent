import argparse
import json
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb

from app.config import settings

FIRST_NAMES_EN = [
    "Sarah", "Michael", "Emily", "David", "Jessica", "Daniel", "Rachel", "James",
    "Olivia", "Matthew", "Sophia", "Christopher", "Hannah", "Andrew", "Grace", "Robert",
]
LAST_NAMES_EN = [
    "Jenkins", "Chen", "Smith", "Johnson", "Brown", "Miller", "Wilson", "Taylor",
    "Anderson", "Thomas", "Clark", "Walker", "Hall", "Allen", "Young", "King",
]
NAMES_VN = [
    "Nguyen Minh Anh", "Tran Hoang Nam", "Le Thu Ha", "Pham Quoc Bao",
    "Hoang Gia Huy", "Vo Thi Lan", "Dang Tuan Kiet", "Bui Ngoc Mai",
    "Doan Duc Thinh", "Ngo Khanh Linh", "Vuong Hai Yen", "Duong Van Minh",
]

EMAIL_DOMAINS = ["example.com", "shopmail.org", "corp-demo.net", "mailtest.io"]
MALFORMED_EMAILS = ["invalid-email", "user@", "@domain.com", "foo bar@test.com"]
MALFORMED_DATES = ["2026-13-45", "31/02/2026", "TBD", "20261201"]
TEST_CARD_NUMBERS = [
    "4111-1111-1111-1111",
    "4242-4242-4242-4242",
    "5500-0000-0000-0004",
    "3782-8224-6310-005",
]

SEGMENTS = ["RETAIL", "SMB", "ENTERPRISE", "VIP"]
COUNTRIES = ["VN", "US", "SG", "JP", "GB"]
CATEGORIES = ["ELECTRONICS", "APPAREL", "HOME", "BEAUTY", "SPORTS", "BOOKS"]
ORDER_STATUSES = ["PENDING", "CONFIRMED", "SHIPPED", "DELIVERED", "CANCELLED", "REFUNDED"]
CHANNELS = ["WEB", "MOBILE_APP", "STORE", "PARTNER"]
PAYMENT_METHODS = ["CARD", "BANK_TRANSFER", "E_WALLET", "COD"]
CARRIERS = ["DHL", "FEDEX", "GHTK", "GHN", "UPS"]
SHIPMENT_STATUSES = ["LABEL_CREATED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED", "RETURNED"]

PRODUCT_ADJECTIVES = ["Pro", "Ultra", "Classic", "Eco", "Smart", "Compact", "Deluxe", "Lite"]
PRODUCT_NOUNS = ["Headphones", "Backpack", "Lamp", "Jacket", "Bottle", "Keyboard", "Watch", "Notebook", "Blender", "Speaker"]


def _format_phone(rng: random.Random, country: str) -> str:
    if country == "VN":
        return f"+84-901-{rng.randint(100, 999)}-{rng.randint(100, 999)}"
    return f"+1-415-555-{rng.randint(1000, 9999)}"


def _slugify(name: str) -> str:
    return "".join(ch for ch in name.lower().replace(" ", ".") if ch.isalnum() or ch == ".")


def seed_warehouse(
    db_path: str | Path = settings.duckdb_path,
    seed: int = 42,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    rng = random.Random(seed)
    now = (as_of or datetime.now(timezone.utc)).replace(tzinfo=None, microsecond=0)
    today = now.date()

    target_path = Path(db_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    conn = duckdb.connect(str(target_path))
    try:
        # Clean rebuild (idempotent)
        for tbl in ("fact_revenue", "shipments", "payments", "orders", "products", "customers"):
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")

        conn.execute(
            """
            CREATE TABLE customers (
                cust_id VARCHAR,
                full_nm VARCHAR,
                c_eml VARCHAR,
                c_phn VARCHAR,
                seg_cd VARCHAR,
                ctry_cd VARCHAR,
                reg_dt VARCHAR,
                upd_ts TIMESTAMP
            );
            CREATE TABLE products (
                prod_id VARCHAR,
                sku_cd VARCHAR,
                prod_nm VARCHAR,
                cat_cd VARCHAR,
                unit_prc DOUBLE,
                cost_amt DOUBLE,
                is_actv BOOLEAN,
                upd_ts TIMESTAMP
            );
            CREATE TABLE orders (
                ord_id VARCHAR,
                cust_id VARCHAR,
                prod_id VARCHAR,
                ord_dt DATE,
                qty INTEGER,
                ord_amt DOUBLE,
                disc_amt DOUBLE,
                ord_sts VARCHAR,
                chnl_cd VARCHAR,
                upd_ts TIMESTAMP
            );
            CREATE TABLE payments (
                pmt_id VARCHAR,
                ord_id VARCHAR,
                pmt_dt DATE,
                pmt_amt DOUBLE,
                pmt_mthd VARCHAR,
                pmt_sts VARCHAR,
                card_ref VARCHAR,
                bill_eml VARCHAR,
                upd_ts TIMESTAMP
            );
            CREATE TABLE shipments (
                shp_id VARCHAR,
                ord_id VARCHAR,
                carr_cd VARCHAR,
                shp_dt VARCHAR,
                dlv_dt VARCHAR,
                shp_sts VARCHAR,
                rcpt_phn VARCHAR,
                upd_ts TIMESTAMP
            );
            CREATE TABLE fact_revenue (
                rev_dt DATE,
                ord_cnt INTEGER,
                gmv_amt DOUBLE,
                disc_tot DOUBLE,
                net_rev DOUBLE,
                rfnd_amt DOUBLE,
                pmt_succ_rt DOUBLE,
                null_cust_rt DOUBLE,
                upd_ts TIMESTAMP
            );
            """
        )

        # ------------------------------------------------------------------
        # 1. customers (~500 rows)
        # ------------------------------------------------------------------
        customer_rows: list[tuple[Any, ...]] = []
        valid_customer_ids: list[str] = []
        customer_emails: dict[str, str] = {}
        customer_phones: dict[str, str] = {}

        num_customers = 500
        for i in range(num_customers):
            cust_id = f"CUST-{i + 1:05d}"
            valid_customer_ids.append(cust_id)
            country = rng.choice(COUNTRIES)
            if i % 3 == 0:
                full_nm = rng.choice(NAMES_VN)
                if country not in ("VN", "SG"):
                    country = "VN"
            else:
                full_nm = f"{rng.choice(FIRST_NAMES_EN)} {rng.choice(LAST_NAMES_EN)}"
            email = f"{_slugify(full_nm)}.{i + 1}@{rng.choice(EMAIL_DOMAINS)}"
            phone = _format_phone(rng, country)
            segment = rng.choices(SEGMENTS, weights=[50, 25, 15, 10], k=1)[0]
            reg_date = (today - timedelta(days=rng.randint(15, 730))).isoformat()
            upd_ts = now - timedelta(hours=rng.randint(1, 20), minutes=rng.randint(0, 59))
            customer_emails[cust_id] = email
            customer_phones[cust_id] = phone
            customer_rows.append((cust_id, full_nm, email, phone, segment, country, reg_date, upd_ts))

        # Inject defects (disjoint slices)
        for idx in range(0, 6):
            row = list(customer_rows[idx])
            row[0] = customer_rows[idx + 200][0]  # duplicate cust_id
            customer_rows[idx] = tuple(row)
        for idx in range(10, 25):
            row = list(customer_rows[idx])
            row[2] = None  # null c_eml (15)
            customer_rows[idx] = tuple(row)
        for idx in range(25, 33):
            row = list(customer_rows[idx])
            row[4] = None  # null seg_cd (8)
            customer_rows[idx] = tuple(row)
        for j, idx in enumerate(range(35, 47)):
            row = list(customer_rows[idx])
            row[2] = MALFORMED_EMAILS[j % len(MALFORMED_EMAILS)]  # malformed c_eml (12)
            customer_rows[idx] = tuple(row)
        for j, idx in enumerate(range(50, 60)):
            row = list(customer_rows[idx])
            row[6] = MALFORMED_DATES[j % len(MALFORMED_DATES)]  # malformed reg_dt (10)
            customer_rows[idx] = tuple(row)

        conn.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            customer_rows,
        )

        # ------------------------------------------------------------------
        # 2. products (~80 rows)
        # ------------------------------------------------------------------
        product_rows: list[tuple[Any, ...]] = []
        product_prices: dict[str, float] = {}
        valid_product_ids: list[str] = []

        num_products = 80
        for i in range(num_products):
            prod_id = f"PROD-{i + 1:04d}"
            valid_product_ids.append(prod_id)
            cat = rng.choice(CATEGORIES)
            sku = f"SKU-{cat[:3]}-{i + 1:04d}"
            name = f"{rng.choice(PRODUCT_ADJECTIVES)} {rng.choice(PRODUCT_NOUNS)} {i + 1}"
            unit_prc = round(rng.uniform(15.0, 450.0), 2)
            cost_amt = round(unit_prc * rng.uniform(0.45, 0.72), 2)
            is_actv = rng.random() > 0.08
            upd_ts = now - timedelta(hours=rng.randint(1, 20), minutes=rng.randint(0, 59))
            product_prices[prod_id] = unit_prc
            product_rows.append((prod_id, sku, name, cat, unit_prc, cost_amt, is_actv, upd_ts))

        # Inject defects (disjoint slices)
        for idx in range(0, 4):
            row = list(product_rows[idx])
            row[4] = -round(rng.uniform(10.0, 80.0), 2)  # negative unit_prc (4)
            product_rows[idx] = tuple(row)
        for idx in range(5, 8):
            row = list(product_rows[idx])
            row[5] = 0.0 if idx == 5 else -round(rng.uniform(5.0, 30.0), 2)  # cost_amt <= 0 (3)
            product_rows[idx] = tuple(row)
        for idx in range(10, 13):
            row = list(product_rows[idx])
            row[3] = None  # null cat_cd (3)
            product_rows[idx] = tuple(row)
        for idx in range(15, 17):
            row = list(product_rows[idx])
            row[1] = product_rows[idx + 30][1]  # duplicate sku_cd (2)
            product_rows[idx] = tuple(row)

        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            product_rows,
        )

        # ------------------------------------------------------------------
        # 3. orders (~2,000 rows over last 60 days)
        # ------------------------------------------------------------------
        order_rows: list[tuple[Any, ...]] = []
        valid_order_records: list[tuple[str, str, Any, float]] = []

        num_orders = 2000
        for i in range(num_orders):
            ord_id = f"ORD-{i + 1:06d}"
            cust_id = rng.choice(valid_customer_ids)
            prod_id = rng.choice(valid_product_ids)
            days_ago = rng.randint(0, 59)
            ord_dt = today - timedelta(days=days_ago)
            qty = rng.randint(1, 5)
            ord_amt = round(product_prices[prod_id] * qty, 2)
            disc_amt = round(ord_amt * rng.choice([0.0, 0.0, 0.05, 0.1, 0.15]), 2)
            ord_sts = rng.choices(ORDER_STATUSES, weights=[8, 12, 15, 50, 10, 5], k=1)[0]
            chnl_cd = rng.choices(CHANNELS, weights=[45, 30, 15, 10], k=1)[0]
            upd_ts = now - timedelta(hours=rng.randint(0, 18), minutes=rng.randint(0, 59))
            order_rows.append((ord_id, cust_id, prod_id, ord_dt, qty, ord_amt, disc_amt, ord_sts, chnl_cd, upd_ts))
            valid_order_records.append((ord_id, cust_id, ord_dt, ord_amt - disc_amt))

        # Inject defects (disjoint slices)
        for idx in range(0, 12):
            row = list(order_rows[idx])
            row[0] = order_rows[idx + 500][0]  # duplicate ord_id (12)
            order_rows[idx] = tuple(row)
        for idx in range(20, 45):
            row = list(order_rows[idx])
            row[1] = None  # null cust_id (25)
            order_rows[idx] = tuple(row)
        for idx in range(50, 68):
            row = list(order_rows[idx])
            row[5] = None  # null ord_amt (18)
            order_rows[idx] = tuple(row)
        for idx in range(70, 85):
            row = list(order_rows[idx])
            row[5] = -round(rng.uniform(20.0, 300.0), 2)  # negative ord_amt (15)
            order_rows[idx] = tuple(row)
        for idx in range(90, 100):
            row = list(order_rows[idx])
            row[4] = 0 if idx % 2 == 0 else -rng.randint(1, 3)  # qty <= 0 (10)
            order_rows[idx] = tuple(row)
        for idx in range(105, 113):
            row = list(order_rows[idx])
            if idx % 2 == 0:
                row[6] = -round(rng.uniform(5.0, 25.0), 2)  # negative disc_amt
            else:
                row[6] = round(float(row[5]) + rng.uniform(20.0, 100.0), 2)  # disc_amt > ord_amt
            order_rows[idx] = tuple(row)
        for idx in range(120, 125):
            row = list(order_rows[idx])
            row[5] = round(rng.uniform(250000.0, 500000.0), 2)  # extreme high ord_amt outliers (5)
            order_rows[idx] = tuple(row)
        for j, idx in enumerate(range(130, 140)):
            row = list(order_rows[idx])
            row[1] = f"CUST-999{j:02d}"  # orphan cust_id (10)
            order_rows[idx] = tuple(row)
        for j, idx in enumerate(range(145, 151)):
            row = list(order_rows[idx])
            row[7] = "UNKNOWN" if j % 2 == 0 else "ERR_99"  # invalid ord_sts (6)
            order_rows[idx] = tuple(row)

        conn.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            order_rows,
        )

        # ------------------------------------------------------------------
        # 4. payments (~1,900 rows)
        # ------------------------------------------------------------------
        payment_rows: list[tuple[Any, ...]] = []
        # Ensure exact 1,900 rows using distinct base orders
        payment_source = valid_order_records[100:2000]  # 1,900 distinct base orders
        for i, (ord_id, cust_id, ord_dt, net_amt) in enumerate(payment_source):
            pmt_id = f"PMT-{i + 1:06d}"
            pmt_dt = min(today, ord_dt + timedelta(days=rng.choice([0, 0, 1])))
            pmt_amt = round(max(1.0, net_amt), 2)
            pmt_mthd = rng.choices(PAYMENT_METHODS, weights=[45, 25, 20, 10], k=1)[0]
            pmt_sts = rng.choices(["SUCCEEDED", "FAILED", "PENDING", "REFUNDED"], weights=[88, 5, 3, 4], k=1)[0]
            card_ref = f"****-****-****-{rng.randint(1000, 9999)}" if pmt_mthd == "CARD" else None
            bill_eml = customer_emails.get(cust_id, f"billing.{i + 1}@example.com")
            upd_ts = now - timedelta(hours=rng.randint(0, 18), minutes=rng.randint(0, 59))
            payment_rows.append((pmt_id, ord_id, pmt_dt, pmt_amt, pmt_mthd, pmt_sts, card_ref, bill_eml, upd_ts))

        # Inject defects (disjoint slices)
        for idx in range(0, 8):
            row = list(payment_rows[idx])
            row[0] = payment_rows[idx + 500][0]  # duplicate pmt_id (8)
            payment_rows[idx] = tuple(row)
        for idx in range(10, 30):
            row = list(payment_rows[idx])
            row[3] = None  # null pmt_amt (20)
            payment_rows[idx] = tuple(row)
        for idx in range(35, 45):
            row = list(payment_rows[idx])
            row[1] = None  # null ord_id (10)
            payment_rows[idx] = tuple(row)
        for idx in range(50, 62):
            row = list(payment_rows[idx])
            row[3] = -round(rng.uniform(10.0, 200.0), 2)  # negative pmt_amt (12)
            payment_rows[idx] = tuple(row)
        for j, idx in enumerate(range(65, 75)):
            row = list(payment_rows[idx])
            row[7] = MALFORMED_EMAILS[j % len(MALFORMED_EMAILS)]  # malformed bill_eml (10)
            payment_rows[idx] = tuple(row)
        for j, idx in enumerate(range(80, 88)):
            row = list(payment_rows[idx])
            row[1] = f"ORD-9999{j:02d}"  # orphan ord_id (8)
            payment_rows[idx] = tuple(row)
        for j, idx in enumerate(range(95, 105)):
            row = list(payment_rows[idx])
            row[4] = "CARD"
            row[6] = TEST_CARD_NUMBERS[j % len(TEST_CARD_NUMBERS)]  # unmasked test PAN (10)
            payment_rows[idx] = tuple(row)

        conn.executemany(
            "INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            payment_rows,
        )

        # ------------------------------------------------------------------
        # 5. shipments (~1,600 rows, STALE freshness >= 72h)
        # ------------------------------------------------------------------
        shipment_rows: list[tuple[Any, ...]] = []
        shipment_source = valid_order_records[400:2000]  # 1,600 rows
        for i, (ord_id, cust_id, ord_dt, _) in enumerate(shipment_source):
            shp_id = f"SHP-{i + 1:06d}"
            carr_cd = rng.choice(CARRIERS)
            shp_date_obj = min(today - timedelta(days=3), ord_dt + timedelta(days=rng.randint(1, 2)))
            shp_dt = shp_date_obj.isoformat()
            shp_sts = rng.choices(SHIPMENT_STATUSES, weights=[10, 20, 10, 55, 5], k=1)[0]
            dlv_dt = (shp_date_obj + timedelta(days=rng.randint(2, 5))).isoformat() if shp_sts == "DELIVERED" else None
            rcpt_phn = customer_phones.get(cust_id, _format_phone(rng, "US"))
            # Stale: all upd_ts <= as_of - 72 hours
            upd_ts = now - timedelta(hours=rng.randint(72, 168), minutes=rng.randint(0, 59))
            shipment_rows.append((shp_id, ord_id, carr_cd, shp_dt, dlv_dt, shp_sts, rcpt_phn, upd_ts))

        # Inject defects (disjoint slices)
        for j, idx in enumerate(range(0, 12)):
            row = list(shipment_rows[idx])
            row[3] = MALFORMED_DATES[j % len(MALFORMED_DATES)]  # malformed shp_dt (12)
            shipment_rows[idx] = tuple(row)
        for idx in range(20, 35):
            row = list(shipment_rows[idx])
            row[2] = None  # null carr_cd (15)
            shipment_rows[idx] = tuple(row)

        conn.executemany(
            "INSERT INTO shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            shipment_rows,
        )

        # ------------------------------------------------------------------
        # 6. fact_revenue (56 daily rows, stopping 4 days before as_of)
        # ------------------------------------------------------------------
        fact_rows: list[tuple[Any, ...]] = []
        # Days -59 .. -4 (56 rows)
        for days_ago in range(59, 3, -1):
            rev_dt = today - timedelta(days=days_ago)
            ord_cnt = rng.randint(30, 40)
            gmv_amt = round(rng.uniform(15000.0, 25000.0), 2)
            disc_tot = round(gmv_amt * rng.uniform(0.04, 0.09), 2)
            rfnd_amt = round(gmv_amt * rng.uniform(0.01, 0.03), 2)
            net_rev = round(gmv_amt - disc_tot - rfnd_amt, 2)
            pmt_succ_rt = round(rng.uniform(0.92, 0.98), 4)
            null_cust_rt = round(rng.uniform(0.0, 0.015), 4)
            # Max upd_ts is as_of - 96 hours (stale, violates 24h SLA)
            hours_old = 96 + (days_ago - 4) * 24
            upd_ts = now - timedelta(hours=hours_old)

            if days_ago == 12:
                # Revenue drop (~75%) & low payment success rate
                gmv_amt = round(gmv_amt * 0.25, 2)
                disc_tot = round(gmv_amt * 0.05, 2)
                rfnd_amt = round(gmv_amt * 0.02, 2)
                net_rev = round(gmv_amt - disc_tot - rfnd_amt, 2)
                pmt_succ_rt = 0.35
            elif days_ago == 7:
                # Revenue spike (~4x)
                gmv_amt = round(gmv_amt * 4.0, 2)
                disc_tot = round(gmv_amt * 0.06, 2)
                rfnd_amt = round(gmv_amt * 0.015, 2)
                net_rev = round(gmv_amt - disc_tot - rfnd_amt, 2)
            elif days_ago == 5:
                # Negative net_rev & out-of-range pmt_succ_rt
                net_rev = -12500.0
                pmt_succ_rt = 1.25
            elif days_ago == 15:
                # Null GMV
                gmv_amt = None

            fact_rows.append(
                (rev_dt, ord_cnt, gmv_amt, disc_tot, net_rev, rfnd_amt, pmt_succ_rt, null_cust_rt, upd_ts)
            )

        conn.executemany(
            "INSERT INTO fact_revenue VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            fact_rows,
        )

        # Build summary
        table_counts: dict[str, int] = {}
        for tbl in ("customers", "products", "orders", "payments", "shipments", "fact_revenue"):
            table_counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])

        summary: dict[str, Any] = {
            "db_path": str(target_path),
            "seed": seed,
            "as_of_utc": now.isoformat(),
            "tables": table_counts,
            "injected_defects": {
                "customers": {
                    "duplicate_cust_id": 6,
                    "null_c_eml": 15,
                    "null_seg_cd": 8,
                    "malformed_c_eml": 12,
                    "malformed_reg_dt": 10,
                },
                "products": {
                    "negative_unit_prc": 4,
                    "non_positive_cost_amt": 3,
                    "null_cat_cd": 3,
                    "duplicate_sku_cd": 2,
                },
                "orders": {
                    "duplicate_ord_id": 12,
                    "null_cust_id": 25,
                    "null_ord_amt": 18,
                    "negative_ord_amt": 15,
                    "non_positive_qty": 10,
                    "invalid_disc_amt": 8,
                    "extreme_ord_amt_outliers": 5,
                    "orphan_cust_id": 10,
                    "invalid_ord_sts": 6,
                },
                "payments": {
                    "duplicate_pmt_id": 8,
                    "null_pmt_amt": 20,
                    "null_ord_id": 10,
                    "negative_pmt_amt": 12,
                    "malformed_bill_eml": 10,
                    "orphan_ord_id": 8,
                    "unmasked_test_card_pan": 10,
                },
                "shipments": {
                    "malformed_shp_dt": 12,
                    "null_carr_cd": 15,
                    "stale_freshness_min_hours": 72,
                },
                "fact_revenue": {
                    "revenue_drop_day_minus_12": 1,
                    "revenue_spike_day_minus_7": 1,
                    "negative_net_rev_and_invalid_pmt_succ_rt_day_minus_5": 1,
                    "null_gmv_amt_day_minus_15": 1,
                    "stale_freshness_min_hours": 96,
                },
            },
        }
        return summary
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed local DuckDB warehouse with synthetic DQ data.")
    parser.add_argument("--db-path", default=settings.duckdb_path, help="Path to DuckDB database file.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for deterministic generation.")
    args = parser.parse_args()

    summary = seed_warehouse(db_path=args.db_path, seed=args.seed)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
