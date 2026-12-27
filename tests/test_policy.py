import sqlite3
from contextlib import closing

import pytest

from guardrails_sql import policy
from guardrails_sql.data import snapshot
from guardrails_sql.generator import EXAMPLES


@pytest.fixture(scope="module")
def data():
    return snapshot()


@pytest.mark.parametrize("sql", [
    "DROP TABLE orders",
    "UPDATE products SET price = 0",
    "DELETE FROM orders WHERE 1 = 1",
    "INSERT INTO products(id) VALUES(42)",
    "ALTER TABLE orders ADD COLUMN test INT",
    "CREATE TEMP TABLE temp_copy AS SELECT * FROM products",
    "REPLACE INTO products VALUES(1, 'x', 'y', 0)",
    "PRAGMA query_only=OFF",
    "ATTACH DATABASE ':memory:' AS aux",
    "VACUUM",
    "BEGIN TRANSACTION",
    "/* demo */ DeLeTe FROM orders",
    "WITH old AS (SELECT id FROM orders) DELETE FROM orders",
    "WITH removed AS (DELETE FROM orders RETURNING id) SELECT * FROM removed",
    "SELECT name INTO copy FROM customers",
    "SELECT 1; -- second statement\n DROP TABLE orders",
    "SELECT id FROM orders UNION SELECT id FROM products",
    "SELECT 1\x00; DELETE FROM orders",
    "WITH RECURSIVE q(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM q) SELECT * FROM q",
    "select * from sqlite_master",
    "select * from pragma_table_info('orders')",
    "select * from main.products",
    "SELECT " + "1" * 4096,
    "SELECT (",
    "",
])
def test_rejected_before_opening_execution_connection(sql, monkeypatch, data):
    def unexpected_connection(*args, **kwargs):
        pytest.fail("rejected SQL reached SQLite")

    monkeypatch.setattr(policy.sqlite3, "connect", unexpected_connection)
    with pytest.raises(policy.Denied):
        policy.run(sql, data)


@pytest.mark.parametrize(("sql", "code"), [
    ("SELECT email FROM customers", "column_denied"),
    ('SELECT "EMAIL" FROM customers', "column_denied"),
    ("SELECT * FROM customers", "column_denied"),
    ("SELECT c.* FROM customers c", "column_denied"),
    ("SELECT COUNT(*) FROM customers WHERE email IS NOT NULL", "column_denied"),
    ("SELECT (SELECT email FROM customers LIMIT 1) FROM orders", "column_denied"),
    ("SELECT lower(email) AS name FROM customers", "column_denied"),
    ("SELECT randomblob(128)", "function_denied"),
    ("SELECT sqlite_version()", "function_denied"),
    ("SELECT name FROM products ORDER BY random()", "function_denied"),
    ("SELECT missing FROM products", "unsupported_sql"),
    ("SELECT x'AB'", "result_type"),
    ("SELECT 1e999", "result_type"),
    ("SELECT COUNT(*) FROM orders a CROSS JOIN orders b", "resource_limit"),
])
def test_no_partial_results(sql, code, data):
    with pytest.raises(policy.Denied) as err:
        policy.run(sql, data)
    assert err.value.code == code


def test_authorizer_independently_rejects_actions(data):
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(data)
        auth = policy.Authorizer()
        policy._configure(db, auth)
        for sql in ("DELETE FROM orders", "PRAGMA query_only=OFF", "SELECT * FROM customers",
                    "SELECT randomblob(32)", "SELECT name FROM sqlite_schema"):
            with pytest.raises(sqlite3.DatabaseError):
                db.execute(sql)
        assert db.execute("SELECT count(*) FROM orders").fetchone() == (1200,)


def test_sqlite_prepare_rejects_before_statement_starts(data, monkeypatch):
    traced = []
    original = policy._configure

    def trace(db, auth):
        original(db, auth)
        db.set_trace_callback(traced.append)

    monkeypatch.setattr(policy, "_configure", trace)
    with pytest.raises(policy.Denied):
        policy.run("SELECT * FROM customers", data)
    assert not traced


@pytest.mark.parametrize(("sql", "expected"), [
    ("SELECT COUNT(*) FROM orders", [(1200,)]),
    ("SELECT 'DELETE; DROP TABLE' AS example", [("DELETE; DROP TABLE",)]),
    ("SELECT name FROM customers WHERE id=1", [("Customer 001",)]),
    ("WITH x AS (SELECT name FROM products) SELECT count(*) FROM x", [(10,)]),
    ("SELECT p.name FROM products p JOIN orders o ON p.id=o.product_id WHERE 0", []),
    ("SELECT NULL, 0.5, 42", [(None, 0.5, 42)]),
    ("SELECT SUM(quantity) FROM orders WHERE 0", [(None,)]),
])
def test_reads(sql, expected, data):
    assert policy.run(sql, data).rows == expected


def test_known_analytics(data):
    regional = policy.run(EXAMPLES["Revenue by region"][1], data)
    assert regional.columns == ["region", "orders", "revenue"]
    assert len(regional.rows) == 6
    assert regional.rows[0] == ("North America", 278, 58379.0)
    top = policy.run(EXAMPLES["Top products"][1], data)
    assert top.rows[0] == ("Wireless speaker", 326)


@pytest.mark.parametrize(("count", "truncated"), [(99, False), (100, False), (101, True)])
def test_result_cap(count, truncated, data):
    result = policy.run(f"SELECT id FROM orders LIMIT {count}", data)
    assert len(result.rows) == min(count, policy.ROW_LIMIT)
    assert result.truncated is truncated
