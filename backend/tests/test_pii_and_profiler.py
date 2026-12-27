import pytest
from fastapi.testclient import TestClient

from app.analytics.profiler import TableProfiler
from app.connectors.duckdb_connector import DuckDBConnector
from app.connectors.seed import TEST_CARD_NUMBERS
from app.guardrails.pii_scanner import PIIScanner
from app.main import app


@pytest.fixture(scope="module")
def scanner() -> PIIScanner:
    return PIIScanner()


@pytest.fixture(scope="module")
def profiler(scanner: PIIScanner) -> TableProfiler:
    return TableProfiler(connector=DuckDBConnector(), pii_scanner=scanner)


@pytest.fixture(scope="module")
def pure_presidio_profiler(scanner: PIIScanner) -> TableProfiler:
    return TableProfiler(
        connector=DuckDBConnector(),
        semantic_layer=None,
        pii_scanner=scanner,
        load_default_semantic=False,
    )


def test_pii_scanner_detects_all_four_entities(scanner: PIIScanner) -> None:
    email_finding = scanner.scan_column(["alice@example.com", "bob@corp.org"], column_name="c_eml")
    assert email_finding.is_pii is True
    assert "EMAIL_ADDRESS" in email_finding.detected_entities

    phone_finding = scanner.scan_column(["+1-415-555-0199", "+84-901-234-567"], column_name="c_phn")
    assert phone_finding.is_pii is True
    assert "PHONE_NUMBER" in phone_finding.detected_entities

    person_finding = scanner.scan_column(
        ["Sarah Jenkins", "Michael Chen", "Emily Brown", "David Wilson"],
        column_name="full_nm",
    )
    assert person_finding.is_pii is True
    assert "PERSON" in person_finding.detected_entities

    card_finding = scanner.scan_column(
        ["****-****-****-1234", "****-****-****-5678", "4111-1111-1111-1111"],
        column_name="card_ref",
    )
    assert card_finding.is_pii is True
    assert "CREDIT_CARD" in card_finding.detected_entities


def test_pii_scanner_ignores_non_pii_values(scanner: PIIScanner) -> None:
    enum_finding = scanner.scan_column(["RETAIL", "SMB", "ENTERPRISE", "VIP"], column_name="seg_cd")
    assert enum_finding.is_pii is False
    assert enum_finding.detected_entities == []

    id_finding = scanner.scan_column(["ORD-000001", "ORD-000002", "ORD-000003"], column_name="ord_id")
    assert id_finding.is_pii is False


def test_customers_profile_zero_pii_leakage(profiler: TableProfiler) -> None:
    connector = DuckDBConnector()
    profile = profiler.profile_table("customers")
    serialized = profile.model_dump_json()

    assert set(profile.pii_columns) == {"full_nm", "c_eml", "c_phn"}

    cols = {c.name: c for c in profile.columns}
    for pii_col in ("full_nm", "c_eml", "c_phn"):
        assert cols[pii_col].pii.is_pii is True
        assert cols[pii_col].pii.redacted is True
        assert cols[pii_col].sample_values == []

    # Verify 0% of real emails, phone numbers, or full names from DB leak into serialized profile JSON
    raw_rows = connector.execute_readonly(
        "SELECT full_nm, c_eml, c_phn FROM customers WHERE c_eml IS NOT NULL LIMIT 500"
    )
    for row in raw_rows:
        assert row["full_nm"] not in serialized
        assert row["c_phn"] not in serialized
        if "@" in row["c_eml"]:
            assert row["c_eml"] not in serialized


def test_payments_profile_redacts_credit_cards_and_emails(profiler: TableProfiler) -> None:
    profile = profiler.profile_table("payments", sample_size=150)
    serialized = profile.model_dump_json()

    assert set(profile.pii_columns) == {"card_ref", "bill_eml"}
    cols = {c.name: c for c in profile.columns}
    assert cols["card_ref"].pii.redacted is True
    assert cols["card_ref"].sample_values == []
    assert "CREDIT_CARD" in cols["card_ref"].pii.detected_entities
    assert cols["bill_eml"].pii.redacted is True
    assert cols["bill_eml"].sample_values == []
    assert "EMAIL_ADDRESS" in cols["bill_eml"].pii.detected_entities

    for pan in TEST_CARD_NUMBERS:
        assert pan not in serialized


def test_shipments_profile_pii_and_stale_freshness(profiler: TableProfiler) -> None:
    profile = profiler.profile_table("shipments")
    assert set(profile.pii_columns) == {"rcpt_phn"}
    cols = {c.name: c for c in profile.columns}
    assert cols["rcpt_phn"].sample_values == []
    assert profile.freshness is not None
    assert profile.freshness.is_stale is True
    assert profile.freshness.delay_hours is not None and profile.freshness.delay_hours >= 72.0


def test_orders_profile_stats_and_defects(profiler: TableProfiler) -> None:
    profile = profiler.profile_table("orders")
    cols = {c.name: c for c in profile.columns}

    ord_id = cols["ord_id"]
    assert ord_id.is_primary_key is True
    assert ord_id.duplicate_count == 12

    cust_id = cols["cust_id"]
    assert cust_id.null_count == 25

    ord_amt = cols["ord_amt"]
    assert ord_amt.numeric_stats is not None
    assert ord_amt.numeric_stats.min is not None and ord_amt.numeric_stats.min < 0
    assert ord_amt.numeric_stats.max is not None and ord_amt.numeric_stats.max >= 250000
    assert (
        ord_amt.numeric_stats.p05
        <= ord_amt.numeric_stats.p50
        <= ord_amt.numeric_stats.p95
    )


def test_fact_revenue_freshness_and_metrics(profiler: TableProfiler) -> None:
    profile = profiler.profile_table("fact_revenue")
    assert profile.freshness is not None
    assert profile.freshness.is_stale is True
    assert profile.freshness.delay_hours is not None and profile.freshness.delay_hours >= 96.0
    metric_names = {m.name for m in profile.related_metrics}
    assert {"net_revenue", "refund_rate"}.issubset(metric_names)


def test_pure_presidio_defense_in_depth_without_semantic_layer(pure_presidio_profiler: TableProfiler) -> None:
    customers_profile = pure_presidio_profiler.profile_table("customers", sample_size=150)
    cust_cols = {c.name: c for c in customers_profile.columns}
    for col_name in ("full_nm", "c_eml", "c_phn"):
        assert cust_cols[col_name].pii.declared_in_semantic_layer is False
        assert cust_cols[col_name].pii.is_pii is True
        assert cust_cols[col_name].pii.redacted is True
        assert cust_cols[col_name].sample_values == []

    payments_profile = pure_presidio_profiler.profile_table("payments", sample_size=150)
    pmt_cols = {c.name: c for c in payments_profile.columns}
    assert pmt_cols["card_ref"].pii.declared_in_semantic_layer is False
    assert pmt_cols["card_ref"].pii.is_pii is True
    assert "CREDIT_CARD" in pmt_cols["card_ref"].pii.detected_entities
    assert pmt_cols["card_ref"].sample_values == []


def test_all_tables_exact_pii_columns_zero_false_positives(profiler: TableProfiler) -> None:
    expected = {
        "customers": {"c_eml", "c_phn", "full_nm"},
        "products": set(),
        "orders": set(),
        "payments": {"bill_eml", "card_ref"},
        "shipments": {"rcpt_phn"},
        "fact_revenue": set(),
    }
    profiles = profiler.profile_all_tables(sample_size=150)
    actual = {p.table_name: set(p.pii_columns) for p in profiles}
    assert actual == expected


def test_profiling_api_endpoints() -> None:
    client = TestClient(app)

    resp = client.get("/api/v1/profiling/customers")
    assert resp.status_code == 200
    body = resp.json()
    assert body["table_name"] == "customers"
    assert "c_eml" in body["pii_columns"]

    run_resp = client.post("/api/v1/profiling/run", json={"table_name": "orders", "sample_size": 100})
    assert run_resp.status_code == 200
    assert run_resp.json()["table_name"] == "orders"

    missing_resp = client.get("/api/v1/profiling/nonexistent_table")
    assert missing_resp.status_code == 404
