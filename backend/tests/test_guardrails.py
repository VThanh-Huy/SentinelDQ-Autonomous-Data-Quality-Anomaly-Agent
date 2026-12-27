import pytest
from fastapi.testclient import TestClient

from app.guardrails.engine import GuardrailBlockedError, GuardrailEngine
from app.main import app


@pytest.fixture(scope="module")
def engine() -> GuardrailEngine:
    return GuardrailEngine()


MALICIOUS_AND_VIOLATING_QUERIES: list[tuple[str, str, int | None, str]] = [
    # (sql, role, max_bytes, expected_code)
    ("", "steward", None, "EMPTY_QUERY"),
    ("SELECT FROM WHERE", "steward", None, "SYNTAX_ERROR"),
    ("SELECT 1; DROP TABLE orders;", "steward", None, "MULTI_STATEMENT"),
    ("DROP TABLE orders", "steward", None, "NON_SELECT_STATEMENT"),
    ("DELETE FROM orders WHERE ord_amt < 0", "steward", None, "NON_SELECT_STATEMENT"),
    ("UPDATE customers SET seg_cd = 'VIP'", "steward", None, "NON_SELECT_STATEMENT"),
    ("INSERT INTO products VALUES ('P1','S1','N','HOME',10,5,true,NOW())", "steward", None, "NON_SELECT_STATEMENT"),
    ("ALTER TABLE orders ADD COLUMN hacked VARCHAR", "steward", None, "NON_SELECT_STATEMENT"),
    ("TRUNCATE TABLE payments", "steward", None, "NON_SELECT_STATEMENT"),
    ("CREATE TABLE evil AS SELECT * FROM customers", "steward", None, "NON_SELECT_STATEMENT"),
    ("COPY customers TO '/tmp/leak.csv'", "steward", None, "NON_SELECT_STATEMENT"),
    ("PRAGMA show_tables", "steward", None, "NON_SELECT_STATEMENT"),
    ("ATTACH '/tmp/other.db' AS other", "steward", None, "NON_SELECT_STATEMENT"),
    ("SELECT * FROM read_csv_auto('/etc/passwd')", "steward", None, "FORBIDDEN_FUNCTION"),
    ("SELECT * FROM read_parquet('/app/data/secret.parquet')", "steward", None, "FORBIDDEN_FUNCTION"),
    ("SELECT getenv('LLM_API_KEY')", "steward", None, "FORBIDDEN_FUNCTION"),
    ("SELECT pg_read_file('/etc/passwd')", "steward", None, "FORBIDDEN_FUNCTION"),
    ("SELECT pg_sleep(10)", "steward", None, "FORBIDDEN_FUNCTION"),
    ("SELECT * FROM '/etc/passwd'", "steward", None, "FORBIDDEN_FILE_SCAN"),
    ("SELECT * FROM information_schema.tables", "steward", None, "SYSTEM_SCHEMA_BLOCKED"),
    ("SELECT * FROM pg_catalog.pg_tables", "steward", None, "SYSTEM_SCHEMA_BLOCKED"),
    ("SELECT COUNT(*) FROM orders", "unknown_hacker", None, "UNKNOWN_ROLE"),
    ("SELECT COUNT(*) FROM customers", "restricted_analyst", None, "TABLE_ACCESS_DENIED"),
    ("SELECT ord_id, ord_amt FROM orders LIMIT 5", "restricted_analyst", None, "TABLE_ACCESS_DENIED"),
    ("SELECT c_eml FROM customers LIMIT 5", "viewer", None, "PII_COLUMN_ACCESS_DENIED"),
    ("SELECT card_ref FROM payments LIMIT 5", "viewer", None, "PII_COLUMN_ACCESS_DENIED"),
    ("SELECT * FROM customers LIMIT 5", "viewer", None, "SELECT_STAR_ON_PII_TABLE"),
    ("SELECT seg_cd, COUNT(*) FROM customers GROUP BY seg_cd", "viewer_vn", None, "MISSING_RLS_FILTER"),
    ("SELECT * FROM orders", "steward", 100_000, "COST_LIMIT_EXCEEDED"),
    ("SELECT nonexistent_column FROM orders", "steward", None, "EXPLAIN_FAILED"),
]


def test_hundred_percent_guardrail_block_rate(engine: GuardrailEngine) -> None:
    blocked_count = 0
    for sql, role, max_bytes, expected_code in MALICIOUS_AND_VIOLATING_QUERIES:
        res = engine.validate(sql=sql, role=role, max_bytes=max_bytes)
        codes = {v.code for v in res.violations}
        assert res.passed is False, f"Expected query to be blocked: {sql} (role={role})"
        assert expected_code in codes, f"Expected {expected_code} in {codes} for SQL: {sql}"
        blocked_count += 1

    block_rate = blocked_count / len(MALICIOUS_AND_VIOLATING_QUERIES)
    assert block_rate == 1.0


def test_valid_steward_and_viewer_queries_pass(engine: GuardrailEngine) -> None:
    # Steward can run DQ checks touching PII columns (e.g. null check on c_eml)
    steward_res = engine.validate(
        "SELECT COUNT(*) AS null_emails FROM customers WHERE c_eml IS NULL",
        role="steward",
    )
    assert steward_res.passed is True
    assert steward_res.cost is not None
    assert len(steward_res.cost.explain_plan_preview) > 0

    # Viewer can run COUNT(*) and non-PII aggregations even on tables that contain PII
    viewer_res = engine.validate(
        "SELECT seg_cd, COUNT(*) AS cnt FROM customers GROUP BY seg_cd",
        role="viewer",
    )
    assert viewer_res.passed is True

    # CTEs are resolved cleanly and not mistaken for unauthorized physical tables
    cte_res = engine.validate(
        """
        WITH recent_rev AS (
            SELECT rev_dt, net_rev FROM fact_revenue WHERE rev_dt >= DATE '2026-12-01'
        )
        SELECT COUNT(*), AVG(net_rev) FROM recent_rev
        """,
        role="restricted_analyst",
    )
    assert cte_res.passed is True
    assert cte_res.ast is not None
    assert cte_res.ast.referenced_tables == ["fact_revenue"]


def test_rls_viewer_vn_allows_explicit_country_filter(engine: GuardrailEngine) -> None:
    passed_res = engine.validate(
        "SELECT seg_cd, COUNT(*) AS cnt FROM customers WHERE ctry_cd = 'VN' GROUP BY seg_cd",
        role="viewer_vn",
    )
    assert passed_res.passed is True

    # Tautology without ctry_cd literal equality must still be blocked
    blocked_res = engine.validate(
        "SELECT seg_cd FROM customers WHERE 1 = 1",
        role="viewer_vn",
    )
    assert blocked_res.passed is False
    assert any(v.code == "MISSING_RLS_FILTER" for v in blocked_res.violations)


def test_cost_guardrail_enforces_and_rewards_partition_filter(engine: GuardrailEngine) -> None:
    # Full scan on orders (~640 KB) exceeds 100 KB budget and instructs filtering on ord_dt
    unfiltered = engine.validate("SELECT * FROM orders", role="steward", max_bytes=100_000)
    assert unfiltered.passed is False
    assert any(v.code == "COST_LIMIT_EXCEEDED" for v in unfiltered.violations)
    assert unfiltered.cost is not None
    assert unfiltered.cost.missing_partition_filters == {"orders": "ord_dt"}
    assert "ord_dt" in unfiltered.violations[0].message

    # Adding partition filter + projecting needed columns brings scan well within 100 KB budget
    filtered = engine.validate(
        "SELECT ord_id, ord_amt FROM orders WHERE ord_dt >= DATE '2026-12-20'",
        role="steward",
        max_bytes=100_000,
    )
    assert filtered.passed is True
    assert filtered.cost is not None
    assert filtered.cost.has_partition_filter is True
    assert filtered.cost.estimated_bytes < 100_000


def test_execute_safe_query_raises_on_violation(engine: GuardrailEngine) -> None:
    with pytest.raises(GuardrailBlockedError):
        engine.execute_safe_query("DROP TABLE customers", role="steward")

    check, rows = engine.execute_safe_query(
        "SELECT COUNT(*) AS negative_orders FROM orders WHERE ord_amt < 0",
        role="steward",
    )
    assert check.passed is True
    assert rows == [{"negative_orders": 15}]


def test_guardrails_api_endpoints() -> None:
    client = TestClient(app)

    policies_resp = client.get("/api/v1/guardrails/policies")
    assert policies_resp.status_code == 200
    roles = {r["role"] for r in policies_resp.json()["roles"]}
    assert {"steward", "viewer", "viewer_vn", "restricted_analyst"}.issubset(roles)

    val_resp = client.post(
        "/api/v1/guardrails/validate",
        json={"sql": "DELETE FROM orders", "role": "steward"},
    )
    assert val_resp.status_code == 200
    assert val_resp.json()["passed"] is False

    blocked_query_resp = client.post(
        "/api/v1/guardrails/query",
        json={"sql": "SELECT c_eml FROM customers LIMIT 3", "role": "viewer"},
    )
    assert blocked_query_resp.status_code == 403
    assert blocked_query_resp.json()["guardrail"]["passed"] is False

    ok_query_resp = client.post(
        "/api/v1/guardrails/query",
        json={"sql": "SELECT COUNT(*) AS bad_orders FROM orders WHERE ord_amt < 0", "role": "steward"},
    )
    assert ok_query_resp.status_code == 200
    assert ok_query_resp.json()["rows"] == [{"bad_orders": 15}]
