"""
Neo4j / Cypher integration layer.

Centralizes the platform's single Neo4j driver and every reusable, PARAMETERIZED
Cypher query used for relationship investigation. User-supplied values (account
IDs, customer IDs, search terms) are always passed as query parameters ($name) -
never string-concatenated into Cypher text. The only values ever interpolated
into a query string are integers that have been validated/clamped in Python
(hop counts) - Cypher's variable-length path syntax (`*1..N`) does not accept
query parameters, only literals, so bounded, type-checked integers are the one
exception, and they can never carry injected Cypher.

Schema (reuses the Account/TRANSACTS terminology already used in this app's
Cypher hints and Neo4j Browser setup snippet):

    (:Customer {customer_id, full_name, kyc_status, risk_level, risk_score,
                 segment, country})
    (:Account  {account_id, account_type, status, risk_level, risk_score,
                 opened_date})
    (:Customer)-[:OWNS]->(:Account)
    (:Account)-[:TRANSACTS {tx_id, amount, currency, tx_type, ts, is_flagged,
                              scenario}]->(:Account)

This graph is a Neo4j mirror of the same SQLite data NetworkX already analyzes
in-process (core/network_intel.py, which remains the platform's default/fast
engine and is never made to depend on Neo4j being reachable). Neo4j is optional
infrastructure: every function here degrades to raising a clear, catchable
exception when the database is unreachable, and every caller in pages/ catches
that and shows a fallback notice rather than crashing the page.
"""

import os
import threading
import time

from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError

_driver = None
_driver_lock = threading.Lock()
_health_cache = {"ts": 0.0, "ok": False, "error": None}
_HEALTH_CACHE_SECONDS = 15
_MAX_HOPS = 8


class Neo4jUnavailable(RuntimeError):
    """Raised when the Neo4j driver cannot reach a server. Callers should
    catch this specifically and fall back to the NetworkX engine / show a
    'Neo4j not connected' notice, rather than letting the page crash."""


def _setting(name: str, default: str = "") -> str:
    """Environment variable first (.env locally, container env in Docker),
    falling back to Streamlit secrets — hosts like Streamlit Community Cloud
    have no .env file, so an optional hosted Neo4j (e.g. Neo4j Aura) is
    configured there via st.secrets instead."""
    val = os.getenv(name)
    if val:
        return val
    try:
        import streamlit as st
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return default


def _config() -> dict:
    return {
        "uri": _setting("NEO4J_URI", "bolt://localhost:7687"),
        "username": _setting("NEO4J_USERNAME", _setting("NEO4J_USER", "neo4j")),
        "password": _setting("NEO4J_PASSWORD", ""),
        "database": _setting("NEO4J_DATABASE", "neo4j"),
    }


def get_driver():
    global _driver
    if _driver is not None:
        return _driver
    with _driver_lock:
        if _driver is None:
            cfg = _config()
            _driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["username"], cfg["password"]))
    return _driver


def close_driver() -> None:
    global _driver
    with _driver_lock:
        if _driver is not None:
            try:
                _driver.close()
            except Exception:
                pass
            _driver = None


def is_available(force: bool = False) -> tuple[bool, str | None]:
    """Cheap, cached connectivity check - avoids round-tripping to Neo4j on
    every single page render. Returns (ok, error_message)."""
    now = time.time()
    if not force and (now - _health_cache["ts"]) < _HEALTH_CACHE_SECONDS:
        return _health_cache["ok"], _health_cache["error"]
    try:
        get_driver().verify_connectivity()
        _health_cache.update(ts=now, ok=True, error=None)
        return True, None
    except Exception as e:
        _health_cache.update(ts=now, ok=False, error=str(e))
        return False, str(e)


def run_query(cypher: str, params: dict | None = None) -> list[dict]:
    """Executes one parameterized Cypher statement and returns plain dicts.
    Raises Neo4jUnavailable if the server can't be reached, or the
    underlying Neo4jError for a bad query - callers decide how to degrade."""
    cfg = _config()
    try:
        driver = get_driver()
        with driver.session(database=cfg["database"]) as session:
            result = session.run(cypher, params or {})
            return [dict(record) for record in result]
    except Neo4jError:
        raise
    except Exception as e:
        raise Neo4jUnavailable(str(e)) from e


def _clamp_hops(hops: int, lo: int = 1, hi: int = _MAX_HOPS) -> int:
    """Cypher's `*min..max` variable-length path syntax only accepts integer
    literals, not query parameters - so the hop count must be interpolated
    into the query text. This is safe ONLY because it is coerced to `int`
    and clamped to a fixed range first: a non-numeric value raises here
    rather than ever reaching the query string, so nothing resembling
    injected Cypher can pass through."""
    try:
        h = int(hops)
    except (TypeError, ValueError):
        h = lo
    return max(lo, min(hi, h))


# ---------------------------------------------------------------------------
# Schema setup & data sync
# ---------------------------------------------------------------------------

def ensure_constraints() -> None:
    for stmt in (
        "CREATE CONSTRAINT account_id_unique IF NOT EXISTS FOR (a:Account) REQUIRE a.account_id IS UNIQUE",
        "CREATE CONSTRAINT customer_id_unique IF NOT EXISTS FOR (c:Customer) REQUIRE c.customer_id IS UNIQUE",
        "CREATE INDEX account_risk_level IF NOT EXISTS FOR (a:Account) ON (a.risk_level)",
        "CREATE INDEX tx_flagged IF NOT EXISTS FOR ()-[t:TRANSACTS]-() ON (t.is_flagged)",
    ):
        run_query(stmt)


def clear_graph() -> None:
    run_query("MATCH (n) DETACH DELETE n")


def sync_graph_to_neo4j(customers: list[dict], accounts: list[dict], transactions: list[dict],
                         batch_size: int = 500) -> dict:
    """Idempotent MERGE-based sync from the SQLite dataset (the platform's
    system of record) into Neo4j, so Cypher queries return the same accounts,
    customers and transactions the rest of the app already shows. Safe to
    call repeatedly (e.g. after every demo-data reseed) - MERGE never
    duplicates nodes/relationships."""
    ensure_constraints()
    counts = {"customers": 0, "accounts": 0, "owns": 0, "transacts": 0}

    cust_cypher = """
    UNWIND $rows AS row
    MERGE (c:Customer {customer_id: row.customer_id})
    SET c.full_name = row.full_name, c.kyc_status = row.kyc_status,
        c.risk_level = row.risk_level, c.risk_score = row.risk_score,
        c.segment = row.segment, c.country = row.country
    """
    acct_cypher = """
    UNWIND $rows AS row
    MERGE (a:Account {account_id: row.account_id})
    SET a.account_type = row.account_type, a.status = row.status,
        a.risk_level = row.risk_level, a.risk_score = row.risk_score,
        a.opened_date = row.opened_date, a.customer_id = row.customer_id
    """
    owns_cypher = """
    UNWIND $rows AS row
    MATCH (c:Customer {customer_id: row.customer_id})
    MATCH (a:Account {account_id: row.account_id})
    MERGE (c)-[:OWNS]->(a)
    """
    tx_cypher = """
    UNWIND $rows AS row
    MATCH (s:Account {account_id: row.sender})
    MATCH (r:Account {account_id: row.receiver})
    MERGE (s)-[t:TRANSACTS {tx_id: row.tx_id}]->(r)
    SET t.amount = row.amount, t.currency = row.currency, t.tx_type = row.tx_type,
        t.ts = row.ts, t.is_flagged = row.is_flagged, t.scenario = row.scenario
    """

    def _batches(rows):
        for i in range(0, len(rows), batch_size):
            yield rows[i:i + batch_size]

    for batch in _batches(customers):
        run_query(cust_cypher, {"rows": batch})
        counts["customers"] += len(batch)
    for batch in _batches([a for a in accounts if a.get("customer_id")]):
        run_query(acct_cypher, {"rows": batch})
        counts["accounts"] += len(batch)
        run_query(owns_cypher, {"rows": batch})
        counts["owns"] += len(batch)
    for batch in _batches([a for a in accounts if not a.get("customer_id")]):
        run_query(acct_cypher, {"rows": batch})
        counts["accounts"] += len(batch)
    for batch in _batches(transactions):
        run_query(tx_cypher, {"rows": batch})
        counts["transacts"] += len(batch)

    return counts


def graph_counts() -> dict:
    row = run_query(
        "MATCH (c:Customer) WITH count(c) AS customers "
        "MATCH (a:Account) WITH customers, count(a) AS accounts "
        "MATCH ()-[o:OWNS]->() WITH customers, accounts, count(o) AS owns "
        "MATCH ()-[t:TRANSACTS]->() RETURN customers, accounts, owns, count(t) AS transacts"
    )
    return row[0] if row else {"customers": 0, "accounts": 0, "owns": 0, "transacts": 0}


# ---------------------------------------------------------------------------
# Reusable, parameterized investigation queries
# ---------------------------------------------------------------------------

def get_customer_relationships(customer_id: str) -> list[dict]:
    """Customer -> owned accounts -> that account's counterparties."""
    return run_query(
        """
        MATCH (c:Customer {customer_id: $customer_id})-[:OWNS]->(a:Account)
        OPTIONAL MATCH (a)-[t:TRANSACTS]-(other:Account)
        RETURN a.account_id AS account_id, a.risk_level AS account_risk_level,
               count(DISTINCT other) AS connected_accounts,
               count(DISTINCT t) AS transaction_count,
               collect(DISTINCT other.account_id)[0..25] AS related_account_ids
        """,
        {"customer_id": customer_id},
    )


def get_account_relationships(account_id: str) -> dict | None:
    """Owner customer + incoming/outgoing transaction summary for one account."""
    rows = run_query(
        """
        MATCH (a:Account {account_id: $account_id})
        OPTIONAL MATCH (owner:Customer)-[:OWNS]->(a)
        OPTIONAL MATCH (a)-[out:TRANSACTS]->(dest:Account)
        OPTIONAL MATCH (src:Account)-[inc:TRANSACTS]->(a)
        RETURN a.account_id AS account_id, a.risk_level AS risk_level, a.risk_score AS risk_score,
               owner.customer_id AS customer_id, owner.full_name AS customer_name,
               count(DISTINCT out) AS outgoing_tx_count, coalesce(sum(out.amount), 0) AS outgoing_amount,
               count(DISTINCT inc) AS incoming_tx_count, coalesce(sum(inc.amount), 0) AS incoming_amount,
               collect(DISTINCT dest.account_id) AS sends_to, collect(DISTINCT src.account_id) AS receives_from
        """,
        {"account_id": account_id},
    )
    return rows[0] if rows else None


def get_transaction_history(account_id: str, limit: int = 100) -> list[dict]:
    return run_query(
        """
        MATCH (a:Account {account_id: $account_id})-[t:TRANSACTS]-(other:Account)
        WITH t, a, other, startNode(t) = a AS a_is_sender
        RETURN t.tx_id AS tx_id,
               CASE WHEN a_is_sender THEN a.account_id ELSE other.account_id END AS sender,
               CASE WHEN a_is_sender THEN other.account_id ELSE a.account_id END AS receiver,
               t.amount AS amount, t.currency AS currency, t.tx_type AS tx_type,
               t.ts AS ts, t.is_flagged AS is_flagged, t.scenario AS scenario
        ORDER BY t.ts DESC
        LIMIT $limit
        """,
        {"account_id": account_id, "limit": limit},
    )


def get_connected_accounts(account_id: str, hops: int = 1, limit: int = 50) -> list[dict]:
    hops = _clamp_hops(hops, 1, 4)
    return run_query(
        f"""
        MATCH (a:Account {{account_id: $account_id}})-[:TRANSACTS*1..{hops}]-(connected:Account)
        WHERE connected.account_id <> $account_id
        RETURN DISTINCT connected.account_id AS account_id, connected.risk_level AS risk_level,
               connected.risk_score AS risk_score
        ORDER BY connected.risk_score DESC
        LIMIT $limit
        """,
        {"account_id": account_id, "limit": limit},
    )


def get_transaction_network(account_id: str | None = None, limit: int = 150) -> list[dict]:
    """Edge list (account -> account, with tx properties) for graph
    visualization - centered on one account, or a global sample."""
    if account_id:
        return run_query(
            """
            MATCH (a:Account {account_id: $account_id})-[t:TRANSACTS]-(b:Account)
            WITH a, b, t, startNode(t) = a AS a_is_sender
            RETURN CASE WHEN a_is_sender THEN a.account_id ELSE b.account_id END AS sender,
                   CASE WHEN a_is_sender THEN b.account_id ELSE a.account_id END AS receiver,
                   t.tx_id AS tx_id, t.amount AS amount, t.ts AS ts, t.is_flagged AS is_flagged,
                   a.risk_level AS a_risk_level, b.risk_level AS b_risk_level
            LIMIT $limit
            """,
            {"account_id": account_id, "limit": limit},
        )
    return run_query(
        """
        MATCH (a:Account)-[t:TRANSACTS]->(b:Account)
        RETURN a.account_id AS sender, b.account_id AS receiver, t.tx_id AS tx_id,
               t.amount AS amount, t.ts AS ts, t.is_flagged AS is_flagged,
               a.risk_level AS a_risk_level, b.risk_level AS b_risk_level
        LIMIT $limit
        """,
        {"limit": limit},
    )


def get_money_flow(account_id: str, hops: int = 3, direction: str = "out", limit: int = 300) -> list[dict]:
    """Traces money movement hop-by-hop: source -> intermediary accounts ->
    destination(s), in either direction."""
    hops = _clamp_hops(hops, 1, 5)
    pattern = (
        f"(a:Account {{account_id: $account_id}})-[:TRANSACTS*1..{hops}]->(dest:Account)" if direction == "out"
        else f"(dest:Account)-[:TRANSACTS*1..{hops}]->(a:Account {{account_id: $account_id}})"
    )
    # A variable-length MATCH returns one row per distinct path, so a shared
    # early hop (e.g. every 2- and 3-hop path starting with the same first
    # transfer) would otherwise repeat once per path that contains it.
    # Grouping by the edge's tx_id (unique per transaction) and taking
    # min(hop) collapses that back to one row per edge, at its shortest
    # distance from the source account.
    return run_query(
        f"""
        MATCH path = {pattern}
        UNWIND range(0, size(relationships(path)) - 1) AS idx
        WITH nodes(path)[idx].account_id AS from_account,
             nodes(path)[idx + 1].account_id AS to_account,
             relationships(path)[idx] AS r, idx + 1 AS hop
        RETURN from_account, to_account, r.tx_id AS tx_id, r.amount AS amount, r.ts AS ts,
               min(hop) AS hop
        ORDER BY hop, from_account
        LIMIT $limit
        """,
        {"account_id": account_id, "limit": limit},
    )


def find_suspicious_paths(source_id: str, target_id: str, max_hops: int = 5, limit: int = 15) -> list[dict]:
    """All paths (up to max_hops) between two accounts - for analyst-directed
    path investigation between two specific entities."""
    max_hops = _clamp_hops(max_hops, 1, 6)
    return run_query(
        f"""
        MATCH path = (s:Account {{account_id: $source_id}})-[:TRANSACTS*1..{max_hops}]->(t:Account {{account_id: $target_id}})
        RETURN [n IN nodes(path) | n.account_id] AS account_path,
               [r IN relationships(path) | {{tx_id: r.tx_id, amount: r.amount, ts: r.ts}}] AS transactions,
               length(path) AS hops
        ORDER BY hops ASC
        LIMIT $limit
        """,
        {"source_id": source_id, "target_id": target_id, "limit": limit},
    )


def find_circular_transactions(min_hops: int = 3, max_hops: int = 6, limit: int = 25) -> list[dict]:
    """Raw candidate circular fund-flow patterns (Account A -> B -> ... -> A).
    Deliberately unfiltered - every cycle found is returned with its hop
    count, time span and amount range so an analyst can judge plausibility;
    this does NOT auto-label anything as confirmed fraud."""
    min_hops = _clamp_hops(min_hops, 2, 8)
    max_hops = _clamp_hops(max_hops, min_hops, 8)
    return run_query(
        f"""
        MATCH path = (a:Account)-[:TRANSACTS*{min_hops}..{max_hops}]->(a)
        WITH a, path, relationships(path) AS rels, nodes(path) AS ns
        RETURN a.account_id AS start_account,
               [n IN ns | n.account_id] AS cycle_accounts,
               [r IN rels | {{tx_id: r.tx_id, amount: r.amount, ts: r.ts}}] AS transactions,
               length(path) AS hops,
               reduce(mn = 1.0e18, r IN rels | CASE WHEN r.amount < mn THEN r.amount ELSE mn END) AS min_amount,
               reduce(mx = 0.0, r IN rels | CASE WHEN r.amount > mx THEN r.amount ELSE mx END) AS max_amount
        LIMIT $limit
        """,
        {"limit": limit},
    )


def find_highly_connected_accounts(min_degree: int = 6, limit: int = 25) -> list[dict]:
    return run_query(
        """
        MATCH (a:Account)-[t:TRANSACTS]-(other:Account)
        WITH a, count(DISTINCT other) AS degree, count(t) AS tx_count, sum(t.amount) AS total_volume
        WHERE degree >= $min_degree
        RETURN a.account_id AS account_id, a.risk_level AS risk_level, degree, tx_count, total_volume
        ORDER BY degree DESC
        LIMIT $limit
        """,
        {"min_degree": min_degree, "limit": limit},
    )


def calculate_network_risk_indicators(account_id: str) -> dict | None:
    """Pure-Cypher network signal (degree, cycle membership, neighbor risk
    profile) - no APOC/GDS plugin assumed, since we can't guarantee those are
    installed on every Neo4j instance this connects to."""
    rows = run_query(
        """
        MATCH (a:Account {account_id: $account_id})
        OPTIONAL MATCH (a)-[:TRANSACTS]-(neighbor:Account)
        WITH a, collect(DISTINCT neighbor) AS neighbors
        OPTIONAL MATCH cyclePath = (a)-[:TRANSACTS*3..6]->(a)
        WITH a, neighbors, count(cyclePath) > 0 AS in_cycle
        RETURN a.account_id AS account_id,
               size(neighbors) AS degree,
               in_cycle,
               size([n IN neighbors WHERE n.risk_level IN ['HIGH','CRITICAL']]) AS high_risk_neighbor_count,
               CASE WHEN size(neighbors) = 0 THEN 0.0
                    ELSE reduce(s = 0.0, n IN neighbors | s + coalesce(n.risk_score, 0)) / size(neighbors)
               END AS avg_neighbor_risk_score
        """,
        {"account_id": account_id},
    )
    return rows[0] if rows else None


def get_related_entities(entity_type: str, entity_id: str) -> dict:
    """Dispatcher used by Entity Search / Alert / Case views, which only know
    an entity type + id and want "whatever Neo4j knows about this entity"."""
    if entity_type == "customer":
        return {"type": "customer", "relationships": get_customer_relationships(entity_id)}
    if entity_type == "account":
        return {"type": "account", "relationships": get_account_relationships(entity_id)}
    return {"type": entity_type, "relationships": []}


# ---------------------------------------------------------------------------
# Cypher Query Explorer catalog
#
# Predefined, parameterized queries for the authorized-user Explorer UI
# (pages/cypher_explorer.py). Each entry pairs the exact Cypher text shown to
# the user (for transparency) with the real function that executes it — the
# UI never lets a normal user type or edit a query string directly.
# ---------------------------------------------------------------------------

PREDEFINED_QUERIES = [
    {
        "key": "account_transaction_history",
        "name": "Account Transaction History",
        "description": "All transactions touching one account, most recent first.",
        "params": [{"name": "account_id", "label": "Account ID", "type": "account", "default": ""}],
        "cypher": ("MATCH (a:Account {account_id: $account_id})-[t:TRANSACTS]-(other:Account)\n"
                   "RETURN t.tx_id, sender, receiver, t.amount, t.ts, t.is_flagged\n"
                   "ORDER BY t.ts DESC LIMIT $limit"),
        "run": lambda p: get_transaction_history(p["account_id"], limit=int(p.get("limit", 100))),
    },
    {
        "key": "connected_accounts",
        "name": "Connected Accounts",
        "description": "Accounts reachable from one account within N hops of TRANSACTS relationships.",
        "params": [
            {"name": "account_id", "label": "Account ID", "type": "account", "default": ""},
            {"name": "hops", "label": "Hops", "type": "int", "default": 2, "min": 1, "max": 4},
        ],
        "cypher": ("MATCH (a:Account {account_id: $account_id})-[:TRANSACTS*1..{hops}]-(connected:Account)\n"
                   "WHERE connected.account_id <> $account_id\n"
                   "RETURN DISTINCT connected.account_id, connected.risk_level, connected.risk_score\n"
                   "ORDER BY connected.risk_score DESC LIMIT $limit"),
        "run": lambda p: get_connected_accounts(p["account_id"], hops=int(p.get("hops", 2)), limit=int(p.get("limit", 50))),
    },
    {
        "key": "customer_relationships",
        "name": "Customer Relationships",
        "description": "A customer's owned accounts and each account's connectivity.",
        "params": [{"name": "customer_id", "label": "Customer ID", "type": "customer", "default": ""}],
        "cypher": ("MATCH (c:Customer {customer_id: $customer_id})-[:OWNS]->(a:Account)\n"
                   "OPTIONAL MATCH (a)-[t:TRANSACTS]-(other:Account)\n"
                   "RETURN a.account_id, count(DISTINCT other) AS connected_accounts, count(DISTINCT t) AS transaction_count"),
        "run": lambda p: get_customer_relationships(p["customer_id"]),
    },
    {
        "key": "transaction_network",
        "name": "Transaction Network",
        "description": "Account -> Transaction -> Account edge list, centered on one account (or a global sample).",
        "params": [
            {"name": "account_id", "label": "Account ID (optional)", "type": "account_optional", "default": ""},
            {"name": "limit", "label": "Max edges", "type": "int", "default": 100, "min": 10, "max": 500},
        ],
        "cypher": ("MATCH (a:Account)-[t:TRANSACTS]-(b:Account)\n"
                   "RETURN a.account_id, b.account_id, t.tx_id, t.amount, t.ts, t.is_flagged\n"
                   "LIMIT $limit"),
        "run": lambda p: get_transaction_network(p.get("account_id") or None, limit=int(p.get("limit", 100))),
    },
    {
        "key": "money_flow",
        "name": "Money Flow",
        "description": "Traces fund movement hop-by-hop from (or into) one account.",
        "params": [
            {"name": "account_id", "label": "Account ID", "type": "account", "default": ""},
            {"name": "hops", "label": "Hops", "type": "int", "default": 3, "min": 1, "max": 5},
            {"name": "direction", "label": "Direction", "type": "choice", "choices": ["out", "in"], "default": "out"},
        ],
        "cypher": ("MATCH path = (a:Account {account_id: $account_id})-[:TRANSACTS*1..{hops}]->(dest:Account)\n"
                   "RETURN from_account, to_account, tx_id, amount, ts, hop\n"
                   "ORDER BY hop LIMIT $limit"),
        "run": lambda p: get_money_flow(p["account_id"], hops=int(p.get("hops", 3)), direction=p.get("direction", "out")),
    },
    {
        "key": "suspicious_paths",
        "name": "Suspicious Paths (Path Analysis)",
        "description": "All paths between two specific accounts, up to a hop limit.",
        "params": [
            {"name": "source_id", "label": "Source Account ID", "type": "account", "default": ""},
            {"name": "target_id", "label": "Target Account ID", "type": "account", "default": ""},
            {"name": "max_hops", "label": "Max hops", "type": "int", "default": 5, "min": 1, "max": 6},
        ],
        "cypher": ("MATCH path = (s:Account {account_id: $source_id})-[:TRANSACTS*1..{max_hops}]->(t:Account {account_id: $target_id})\n"
                   "RETURN [n IN nodes(path) | n.account_id] AS account_path, length(path) AS hops\n"
                   "ORDER BY hops LIMIT $limit"),
        "run": lambda p: find_suspicious_paths(p["source_id"], p["target_id"], max_hops=int(p.get("max_hops", 5))),
    },
    {
        "key": "circular_transactions",
        "name": "Circular Transactions",
        "description": "Candidate circular fund-flow patterns (Account A -> ... -> A). Not auto-labeled as fraud.",
        "params": [
            {"name": "min_hops", "label": "Min hops", "type": "int", "default": 3, "min": 2, "max": 8},
            {"name": "max_hops", "label": "Max hops", "type": "int", "default": 6, "min": 2, "max": 8},
        ],
        "cypher": ("MATCH path = (a:Account)-[:TRANSACTS*{min_hops}..{max_hops}]->(a)\n"
                   "RETURN a.account_id AS start_account, [n IN nodes(path) | n.account_id] AS cycle_accounts,\n"
                   "       length(path) AS hops\n"
                   "LIMIT $limit"),
        "run": lambda p: find_circular_transactions(min_hops=int(p.get("min_hops", 3)), max_hops=int(p.get("max_hops", 6))),
    },
    {
        "key": "highly_connected",
        "name": "Highly Connected Accounts",
        "description": "Accounts with an unusually large number of distinct counterparties (potential hubs).",
        "params": [{"name": "min_degree", "label": "Minimum degree", "type": "int", "default": 6, "min": 2, "max": 30}],
        "cypher": ("MATCH (a:Account)-[t:TRANSACTS]-(other:Account)\n"
                   "WITH a, count(DISTINCT other) AS degree, sum(t.amount) AS total_volume\n"
                   "WHERE degree >= $min_degree\n"
                   "RETURN a.account_id, a.risk_level, degree, total_volume ORDER BY degree DESC LIMIT $limit"),
        "run": lambda p: find_highly_connected_accounts(min_degree=int(p.get("min_degree", 6))),
    },
    {
        "key": "network_risk",
        "name": "Network Risk Indicators",
        "description": "Degree, cycle membership and neighbor risk profile for one account.",
        "params": [{"name": "account_id", "label": "Account ID", "type": "account", "default": ""}],
        "cypher": ("MATCH (a:Account {account_id: $account_id})\n"
                   "OPTIONAL MATCH (a)-[:TRANSACTS]-(neighbor:Account)\n"
                   "OPTIONAL MATCH cyclePath = (a)-[:TRANSACTS*3..6]->(a)\n"
                   "RETURN a.account_id, size(collect(DISTINCT neighbor)) AS degree, count(cyclePath) > 0 AS in_cycle"),
        "run": lambda p: [calculate_network_risk_indicators(p["account_id"])],
    },
]

READ_ONLY_FORBIDDEN_KEYWORDS = (
    "CREATE", "MERGE", "DELETE", "SET", "REMOVE", "DROP", "DETACH",
    "CALL DB", "CALL APOC", "LOAD CSV", "FOREACH",
)


def is_read_only_cypher(cypher: str) -> bool:
    """Best-effort guard for the Admin-only ad-hoc query box: rejects any
    statement containing a write/schema keyword. This is a safety net for
    a trusted-but-fallible admin, not a security boundary — normal users
    never see a free-text query box at all (see PREDEFINED_QUERIES above)."""
    upper = cypher.upper()
    return not any(kw in upper for kw in READ_ONLY_FORBIDDEN_KEYWORDS)
