"""Unit tests for AST SQL guardrails, PII blocking, LIMIT caps, and Mode B error sanitization."""

from app.guardrails import sanitize_error_for_mode_b, validate_and_secure_sql


def test_blocks_destructive_and_multi_statements():
    blocked = {"email", "phone", "password"}
    bad_queries = [
        "DROP TABLE orders",
        "DELETE FROM orders WHERE order_id = 1",
        "UPDATE orders SET total_amount = 0",
        "INSERT INTO orders VALUES (999, 1, '2026-01-01', 'ok', 'UPI', 0, 10)",
        "SELECT 1; DROP TABLE orders",
        "PRAGMA table_info(customers)",
    ]
    for q in bad_queries:
        res = validate_and_secure_sql(q, dialect="sqlite", blocked_columns=blocked)
        assert not res.is_valid, f"Expected query to be blocked: {q}"


def test_blocks_pii_columns_and_select_star_on_pii_tables():
    blocked = {"email", "phone", "password"}
    pii_tables = {"customers"}

    r1 = validate_and_secure_sql(
        "SELECT full_name, email FROM customers",
        dialect="sqlite",
        blocked_columns=blocked,
        tables_with_pii=pii_tables,
    )
    assert not r1.is_valid
    assert "email" in r1.error.lower()

    r2 = validate_and_secure_sql(
        "SELECT * FROM customers",
        dialect="sqlite",
        blocked_columns=blocked,
        tables_with_pii=pii_tables,
    )
    assert not r2.is_valid
    assert "select *" in r2.error.lower()

    r3 = validate_and_secure_sql(
        "SELECT c.* FROM customers c JOIN orders o ON c.customer_id = o.customer_id",
        dialect="sqlite",
        blocked_columns=blocked,
        tables_with_pii=pii_tables,
    )
    assert not r3.is_valid

    # COUNT(*) must remain allowed
    r4 = validate_and_secure_sql(
        "SELECT COUNT(*) AS total_customers FROM customers WHERE is_test = 0",
        dialect="sqlite",
        blocked_columns=blocked,
        tables_with_pii=pii_tables,
    )
    assert r4.is_valid


def test_enforces_and_caps_limit():
    blocked = {"email"}
    r1 = validate_and_secure_sql(
        "SELECT product_name, unit_price FROM products",
        dialect="sqlite",
        blocked_columns=blocked,
        max_rows=200,
    )
    assert r1.is_valid
    assert "LIMIT 200" in r1.safe_sql.upper()

    r2 = validate_and_secure_sql(
        "SELECT product_name FROM products LIMIT 9999",
        dialect="sqlite",
        blocked_columns=blocked,
        max_rows=200,
    )
    assert r2.is_valid
    assert "LIMIT 200" in r2.safe_sql.upper()


def test_sanitize_error_for_mode_b():
    raw = "UNIQUE constraint failed: customers.email value 'alice@example.com' near \"secret_val\""
    sanitized = sanitize_error_for_mode_b(raw)
    assert "alice@example.com" not in sanitized
    assert "secret_val" not in sanitized
    assert "<redacted>" in sanitized
