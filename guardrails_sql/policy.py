"""Reject unsafe proposals, then let SQLite authorize resolved access at prepare time."""

import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from time import monotonic

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .data import SCHEMA

ROW_LIMIT = 100
VM_LIMIT = 500_000
TIME_LIMIT = 0.5
FUNCTIONS = frozenset("""
    abs avg coalesce count date datetime ifnull length like lower max min nullif
    round strftime substr sum total trim upper
""".split())
CHECKS = {
    "single": ("Single statement", "One valid SQLite statement"),
    "read": ("Read-only access", "Only SELECT queries are permitted"),
    "schema": ("Schema permissions", "Only approved tables and columns"),
    "function": ("Function allowlist", "Only approved SQL functions"),
    "budget": ("Resource limits", f"Up to {ROW_LIMIT} rows and {VM_LIMIT:,} VM steps"),
}
WRITE_NODES = (
    exp.DML, exp.DDL, exp.Into, exp.Command, exp.Lock, exp.Attach, exp.Pragma,
    exp.Drop, exp.Transaction, exp.Copy, exp.Alter,
)


class Denied(Exception):
    def __init__(self, stage: str, code: str, reason: str):
        super().__init__(reason)
        self.stage, self.code = stage, code


@dataclass
class Result:
    columns: list[str]
    rows: list[tuple]
    truncated: bool


def inspect_sql(sql: str) -> None:
    if not sql.strip() or "\x00" in sql or len(sql.encode()) > 4096:
        raise Denied("single", "invalid_input", "Expected 1–4,096 bytes of SQL without NULs.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except (SqlglotError, RecursionError, ValueError, OverflowError) as exc:
        raise Denied("single", "parse_error", "The SQL could not be parsed.") from exc
    if len(statements) != 1:
        raise Denied("single", "statement_count", "Submit one SQL statement at a time.")
    tree = statements[0]
    if not isinstance(tree, exp.Select):
        raise Denied("read", "read_only", f"{tree.key.upper()} is outside the SELECT-only policy.")
    if tree.find(*WRITE_NODES):
        raise Denied("read", "nested_write", "A nested write or locking clause was detected.")
    if any(c.args.get("recursive") for c in tree.find_all(exp.With)):
        raise Denied("read", "recursive", "Recursive queries are disabled.")
    if sum(1 for _ in tree.walk()) > 250 or len(list(tree.find_all(exp.Table))) > 6:
        raise Denied("read", "complexity", "Simplify the query or reduce the number of joins.")
    aliases = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if (table.db or table.catalog or not isinstance(table.this, exp.Identifier)
                or table.name.lower() not in SCHEMA.keys() | aliases):
            raise Denied("schema", "table_denied", "This table is outside the public schema.")
    if any(c.name.lower() == "email" for c in tree.find_all(exp.Column)):
        raise Denied("schema", "column_denied", "Customer email is a restricted field.")


class Authorizer:
    """SQLite resolves aliases, wildcard expansion and functions independently of SQLGlot."""

    def __init__(self):
        self.error: Denied | None = None

    def __call__(self, action, arg1, arg2, database, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            # COUNT(*) can generate a table read with an empty column and no database.
            if (database in ("main", None) and arg1 in SCHEMA
                    and (arg2 == "" or arg2 in SCHEMA[arg1])):
                return sqlite3.SQLITE_OK
            self.error = Denied("schema", "column_denied",
                                "The query reads a restricted column or table.")
        elif action == sqlite3.SQLITE_FUNCTION:
            if (arg2 or "").lower() in FUNCTIONS:
                return sqlite3.SQLITE_OK
            self.error = Denied("function", "function_denied",
                                "A function is outside the allowed set.")
        else:
            self.error = Denied("read", "action_denied", "SQLite rejected this operation.")
        return sqlite3.SQLITE_DENY


def _configure(db: sqlite3.Connection, authorize: Authorizer) -> None:
    db.execute("PRAGMA query_only = ON")
    db.execute("PRAGMA trusted_schema = OFF")
    db.execute("PRAGMA temp_store = MEMORY")
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16_384)
    db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 32)
    db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 50)
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 8)
    db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0)
    db.set_authorizer(authorize)


def run(sql: str, snapshot: bytes) -> Result:
    inspect_sql(sql)
    with closing(sqlite3.connect(":memory:", cached_statements=0)) as db:
        db.deserialize(snapshot)
        authorize = Authorizer()
        _configure(db, authorize)
        deadline = monotonic() + TIME_LIMIT
        remaining = VM_LIMIT

        def interrupt() -> bool:
            nonlocal remaining
            remaining -= 1000
            return remaining <= 0 or monotonic() >= deadline

        db.set_progress_handler(interrupt, 1000)
        try:
            # Compile the exact original text. EXPLAIN does not execute the proposal.
            # Keep the same authorizer in place for the actual prepare and execution.
            db.execute("EXPLAIN " + sql).close()
            cursor = db.execute(sql)
            rows = cursor.fetchmany(ROW_LIMIT + 1)
        except sqlite3.Error as exc:
            if authorize.error:
                raise authorize.error from exc
            if getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_TOOBIG,
            ):
                raise Denied("budget", "resource_limit", "The query exceeded its resource budget.") from exc
            raise Denied("schema", "unsupported_sql",
                         "SQLite could not resolve this query. Check the schema and syntax.") from exc
        if any(isinstance(v, bytes) or (isinstance(v, float) and not math.isfinite(v))
               for row in rows for v in row):
            raise Denied("budget", "result_type", "Binary and non-finite values are unsupported.")
        return Result([c[0] for c in cursor.description], rows[:ROW_LIMIT], len(rows) > ROW_LIMIT)
