"""
Structured storage layer for the AML Intelligence Platform.

Uses a single-file SQLite database (aml_platform.db) for all relational,
transactional and case-management data. Neo4j / NetworkX remain the engines
used specifically for relationship & network analysis (see network_intel.py) -
per the architecture guideline that relational/business data should live in
a real database rather than loose JSON files, while graph analytics is kept
separate for the workloads it's actually good at.
"""

import os
import sqlite3
import threading
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "aml_platform.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_code TEXT UNIQUE,
    username TEXT UNIQUE NOT NULL,
    email TEXT,
    password_hash TEXT NOT NULL,
    hash_algo TEXT NOT NULL DEFAULT 'argon2',
    full_name TEXT,
    role TEXT NOT NULL DEFAULT 'VIEWER',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT,
    last_login TEXT,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT UNIQUE NOT NULL,
    full_name TEXT,
    kyc_status TEXT DEFAULT 'PENDING',
    risk_level TEXT DEFAULT 'LOW',
    risk_score REAL DEFAULT 0,
    prev_risk_score REAL DEFAULT 0,
    country TEXT,
    segment TEXT,
    onboarded_at TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT UNIQUE NOT NULL,
    customer_id TEXT,
    account_type TEXT,
    status TEXT DEFAULT 'ACTIVE',
    opened_date TEXT,
    risk_score REAL DEFAULT 0,
    risk_level TEXT DEFAULT 'LOW'
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_id TEXT UNIQUE NOT NULL,
    sender TEXT,
    receiver TEXT,
    amount REAL,
    currency TEXT DEFAULT 'USD',
    tx_type TEXT,
    channel TEXT,
    location TEXT,
    ts TEXT,
    is_fraud INTEGER DEFAULT 0,
    is_flagged INTEGER DEFAULT 0,
    risk_score REAL DEFAULT 0,
    scenario TEXT
);
CREATE INDEX IF NOT EXISTS idx_tx_sender ON transactions(sender);
CREATE INDEX IF NOT EXISTS idx_tx_receiver ON transactions(receiver);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id TEXT UNIQUE NOT NULL,
    tx_id TEXT,
    customer_id TEXT,
    account_id TEXT,
    alert_type TEXT,
    risk_score REAL DEFAULT 0,
    severity TEXT DEFAULT 'LOW',
    status TEXT DEFAULT 'NEW',
    reasons TEXT,
    created_at TEXT,
    assigned_to TEXT
);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT UNIQUE NOT NULL,
    title TEXT,
    customer_id TEXT,
    account_id TEXT,
    alert_id TEXT,
    risk_score REAL DEFAULT 0,
    case_type TEXT,
    priority TEXT DEFAULT 'MEDIUM',
    investigator TEXT,
    created_at TEXT,
    due_date TEXT,
    status TEXT DEFAULT 'OPEN',
    decision TEXT,
    decided_at TEXT,
    decided_by TEXT
);

CREATE TABLE IF NOT EXISTS case_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    author TEXT,
    note TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS case_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    filename TEXT,
    content BLOB,
    content_type TEXT,
    uploaded_by TEXT,
    uploaded_at TEXT
);

CREATE TABLE IF NOT EXISTS case_timeline (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    event TEXT,
    ts TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    username TEXT,
    action TEXT,
    entity TEXT,
    entity_id TEXT,
    prev_value TEXT,
    new_value TEXT
);

CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_code TEXT UNIQUE NOT NULL,
    name TEXT,
    description TEXT,
    category TEXT,
    threshold REAL,
    risk_points REAL,
    severity TEXT,
    active INTEGER DEFAULT 1,
    triggered_count INTEGER DEFAULT 0,
    false_positive_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT,
    role TEXT,
    message TEXT,
    ntype TEXT,
    created_at TEXT,
    read INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT UNIQUE NOT NULL,
    report_type TEXT,
    generated_by TEXT,
    generated_at TEXT,
    filters TEXT,
    summary TEXT
);
"""


# A fresh sqlite3.connect() per query used to be the norm here, but this
# project's working copy lives inside a OneDrive-synced folder: OneDrive's
# cloud-sync filter driver intercepts every file open/commit, and on this
# filesystem that overhead runs ~50-80ms *per connection* (see the note in
# demo_data.py). Reusing one connection for the life of the process turns
# dozens of per-page connect+commit round trips into a handful of statements
# on an already-open handle, which is the difference between a page taking
# seconds vs. tens of milliseconds. `synchronous=NORMAL` is the standard
# pairing with WAL mode: it skips the fsync-per-commit (another OneDrive-
# intercepted syscall) while WAL still keeps the database consistent against
# an application crash.
_conn_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        _conn = conn
    return _conn


def init_db() -> None:
    with _conn_lock:
        get_conn().executescript(SCHEMA)
        get_conn().commit()


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with _conn_lock:
        cur = get_conn().execute(sql, params)
        return cur.fetchall()


def query_one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: tuple = ()) -> int:
    """Runs an INSERT/UPDATE/DELETE, returns lastrowid (for INSERT)."""
    with _conn_lock:
        cur = get_conn().execute(sql, params)
        get_conn().commit()
        return cur.lastrowid


def executemany(sql: str, seq_of_params: list[tuple]) -> None:
    with _conn_lock:
        get_conn().executemany(sql, seq_of_params)
        get_conn().commit()


def get_meta(key: str, default=None):
    row = query_one("SELECT value FROM meta WHERE key = ?", (key,))
    return row["value"] if row else default


def set_meta(key: str, value: str) -> None:
    execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")
