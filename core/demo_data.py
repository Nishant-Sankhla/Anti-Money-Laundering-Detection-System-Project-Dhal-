"""
DEMO / SIMULATED data generator.

Populates the SQLite store with a realistic-looking but entirely synthetic
book of customers, accounts and transactions, deliberately including seven
well-known suspicious-activity archetypes so every module in the platform
(alerts, cases, network intelligence, risk scoring) has real data to work
against. This is clearly demo data — see the "DEMO DATA" badge shown
throughout the UI — and must never be presented as real financial records.

Idempotent: seeding only happens once (tracked in the `meta` table). Call
`reset_demo_data()` to wipe and regenerate.
"""

import random
from datetime import datetime, timedelta

import numpy as np

from core import db
from core import risk_engine
from core import audit
from core import notifications as notif

random.seed(42)
np.random.seed(42)

CUSTOMER_NAMES = [
    "Aarav Mehta", "Priya Sharma", "Rohan Kapoor", "Ananya Iyer", "Vikram Nair",
    "Isha Verma", "Karan Malhotra", "Neha Gupta", "Arjun Reddy", "Divya Menon",
    "Sanjay Rao", "Meera Pillai", "Aditya Joshi", "Kavya Desai", "Rahul Bhatt",
    "Sneha Kulkarni", "Manish Chopra", "Pooja Agarwal", "Siddharth Rana", "Tanvi Shah",
    "Global Traders LLC", "Orion Import-Export Ltd", "Bluewave Logistics Inc",
    "Silverline Holdings", "Crestview Consulting", "Harborpoint Ventures",
    "Nexus Freight Co", "Alpine Commodities Ltd", "Redstone Capital Partners",
    "Meridian Textiles Pvt Ltd",
]
COUNTRIES = ["IN", "AE", "SG", "US", "GB", "HK", "CH", "KY", "PA"]
HIGH_RISK_COUNTRIES = {"KY", "PA", "AE"}
SEGMENTS = ["RETAIL", "RETAIL", "RETAIL", "CORPORATE", "CORPORATE", "PEP"]
TX_TYPES = ["TRANSFER", "CASH_OUT", "CASH_IN", "PAYMENT", "DEBIT"]
CHANNELS = ["Online Banking", "Mobile App", "Branch", "Wire", "ATM"]

N_BASELINE_CUSTOMERS = 90
DEMO_USERS = ["analyst", "investigator", "manager"]

# Generation is buffered in memory and flushed with a handful of executemany()
# calls at the end (see flush_buffers()) rather than one INSERT+commit per
# row. On this filesystem an individual commit costs ~50-80ms (OneDrive-synced
# folders add sync-filter overhead to every write) — buffering turns ~600
# single-row commits into 3, which is the difference between a multi-minute
# and a multi-second first run.
_customers_buf: list[tuple] = []
_accounts_buf: list[tuple] = []
_tx_buf: list[tuple] = []
_seen_customers: set = set()
_seen_accounts: set = set()


def _reset_buffers():
    _customers_buf.clear()
    _accounts_buf.clear()
    _tx_buf.clear()
    _seen_customers.clear()
    _seen_accounts.clear()


def flush_buffers():
    if _customers_buf:
        db.executemany(
            """INSERT OR IGNORE INTO customers (customer_id, full_name, kyc_status, risk_level, risk_score, country, segment, onboarded_at)
               VALUES (?, ?, ?, 'LOW', 0, ?, ?, ?)""",
            _customers_buf,
        )
    if _accounts_buf:
        db.executemany(
            """INSERT OR IGNORE INTO accounts (account_id, customer_id, account_type, status, opened_date, risk_score, risk_level)
               VALUES (?, ?, ?, 'ACTIVE', ?, 0, 'LOW')""",
            _accounts_buf,
        )
    if _tx_buf:
        db.executemany(
            """INSERT INTO transactions (tx_id, sender, receiver, amount, currency, tx_type, channel, location, ts, is_fraud, is_flagged, risk_score, scenario)
               VALUES (?, ?, ?, ?, 'USD', ?, ?, ?, ?, ?, ?, 0, ?)""",
            _tx_buf,
        )
    _reset_buffers()


def _tx_counter():
    n = [0]

    def next_id():
        n[0] += 1
        return f"TXN-{100000 + n[0]}"
    return next_id


def _make_customer(idx: int, name: str, segment: str = None) -> str:
    customer_id = f"CUS-{500000 + idx}"
    if customer_id in _seen_customers:
        return customer_id
    _seen_customers.add(customer_id)
    segment = segment or random.choice(SEGMENTS)
    country = random.choice(COUNTRIES)
    kyc = "VERIFIED" if random.random() > 0.08 else random.choice(["PENDING", "FAILED"])
    onboarded = (datetime.now() - timedelta(days=random.randint(30, 1500))).isoformat(timespec="seconds")
    _customers_buf.append((customer_id, name, kyc, country, segment, onboarded))
    return customer_id


def _make_account(idx: int, customer_id: str, opened_days_ago: int = None) -> str:
    account_id = f"ACC-{100000 + idx}"
    if account_id in _seen_accounts:
        return account_id
    _seen_accounts.add(account_id)
    opened_days_ago = opened_days_ago if opened_days_ago is not None else random.randint(60, 2000)
    opened = (datetime.now() - timedelta(days=opened_days_ago)).strftime("%Y-%m-%d")
    _accounts_buf.append((account_id, customer_id, random.choice(["SAVINGS", "CURRENT", "MERCHANT"]), opened))
    return account_id


def _insert_tx(tx_id, sender, receiver, amount, tx_type, ts, scenario=None, flagged=False):
    _tx_buf.append((tx_id, sender, receiver, round(amount, 2), tx_type, random.choice(CHANNELS),
                    random.choice(COUNTRIES), ts, int(bool(scenario)), int(flagged), scenario))


def _baseline_transactions(accounts: list[str], next_id, days: int = 90, per_account: int = 6):
    # Real customers mostly transact with a small, stable set of counterparties
    # (employer, a few merchants, family) rather than uniformly-random accounts.
    # Give each account a small fixed circle so the baseline graph looks like
    # ordinary banking activity instead of a dense random-mixing graph, which
    # would itself present as suspicious (artificial hubs / fan-out / noise
    # cycles) and drown out the intentionally-injected scenarios below.
    circles = {acc: random.sample([a for a in accounts if a != acc], k=min(3, max(len(accounts) - 1, 1))) for acc in accounts}
    for acc in accounts:
        for _ in range(random.randint(2, per_account)):
            if circles[acc] and random.random() < 0.85:
                other = random.choice(circles[acc])
            else:
                other = random.choice([a for a in accounts if a != acc])
            amount = float(np.random.exponential(4000)) + 50
            ts = (datetime.now() - timedelta(days=random.randint(0, days), hours=random.randint(0, 23))).isoformat(timespec="seconds")
            sender, receiver = (acc, other) if random.random() > 0.5 else (other, acc)
            _insert_tx(next_id(), sender, receiver, amount, random.choice(TX_TYPES), ts)


def _scenario_large_transaction(next_id) -> tuple[str, str]:
    cust = _make_customer(901, "Devraj Oberoi")
    acc = _make_account(901, cust)
    other = _make_account(902, cust if random.random() < 0.3 else _make_customer(902, "Fenwick Offshore Trading"))
    ts = (datetime.now() - timedelta(days=random.randint(1, 10))).isoformat(timespec="seconds")
    _insert_tx(next_id(), acc, other, 850000, "TRANSFER", ts, scenario="Large Transaction", flagged=True)
    return acc, cust


def _scenario_structuring(next_id) -> tuple[str, str]:
    cust = _make_customer(903, "Kunal Bhasin")
    acc = _make_account(903, cust)
    receiver = _make_account(904, _make_customer(904, "Westbridge Currency Exchange"))
    base = datetime.now() - timedelta(days=3)
    for i in range(5):
        ts = (base + timedelta(hours=i * 5)).isoformat(timespec="seconds")
        amount = random.uniform(9000, 9900)
        _insert_tx(next_id(), acc, receiver, amount, "CASH_OUT", ts, scenario="Structuring / Smurfing", flagged=True)
    return acc, cust


def _scenario_rapid_transfers(next_id) -> tuple[str, str]:
    cust = _make_customer(905, "Ritika Sarin")
    acc = _make_account(905, cust)
    base = datetime.now() - timedelta(days=2)
    for i in range(12):
        other = _make_account(700 + i, cust if i % 4 == 0 else _make_customer(700 + i, f"Counterparty {700+i}"))
        ts = (base + timedelta(minutes=i * 12)).isoformat(timespec="seconds")
        _insert_tx(next_id(), acc, other, random.uniform(15000, 60000), "TRANSFER", ts, scenario="Rapid Transfers", flagged=True)
    return acc, cust


def _scenario_circular(next_id) -> list[str]:
    accs = []
    for i, name in enumerate(["Circular Ring A", "Circular Ring B", "Circular Ring C", "Circular Ring D"]):
        cust = _make_customer(930 + i, name)
        accs.append(_make_account(930 + i, cust))
    base = datetime.now() - timedelta(days=4)
    amount = 240000
    for i in range(len(accs)):
        src, dst = accs[i], accs[(i + 1) % len(accs)]
        ts = (base + timedelta(hours=i * 6)).isoformat(timespec="seconds")
        _insert_tx(next_id(), src, dst, amount * random.uniform(0.95, 1.0), "TRANSFER", ts, scenario="Circular Transaction", flagged=True)
    return accs


def _scenario_multi_account_network(next_id) -> tuple[str, str]:
    hub_cust = _make_customer(940, "Orbital Trade Finance Ltd")
    hub = _make_account(940, hub_cust)
    base = datetime.now() - timedelta(days=6)
    feeders = []
    for i in range(9):
        cust = _make_customer(941 + i, f"Feeder Entity {i+1}")
        acc = _make_account(941 + i, cust)
        feeders.append(acc)
        ts = (base + timedelta(hours=i * 3)).isoformat(timespec="seconds")
        _insert_tx(next_id(), acc, hub, random.uniform(20000, 90000), "TRANSFER", ts, scenario="Multi-Account Network (Fan-In)", flagged=True)
    outflow_target = _make_account(950, _make_customer(950, "Distant Holdings SA"))
    ts_out = (base + timedelta(days=1)).isoformat(timespec="seconds")
    _insert_tx(next_id(), hub, outflow_target, 620000, "CASH_OUT", ts_out, scenario="Multi-Account Network (Layering Out)", flagged=True)
    return hub, hub_cust


def _scenario_dormant_account(next_id) -> tuple[str, str]:
    cust = _make_customer(960, "Old Trust Holdings")
    acc = _make_account(960, cust, opened_days_ago=1400)
    old_ts = (datetime.now() - timedelta(days=200)).isoformat(timespec="seconds")
    other = _make_account(961, _make_customer(961, "Retail Counterparty"))
    _insert_tx(next_id(), other, acc, 1200, "CASH_IN", old_ts)
    ts = (datetime.now() - timedelta(days=random.randint(0, 3))).isoformat(timespec="seconds")
    _insert_tx(next_id(), acc, other, 320000, "TRANSFER", ts, scenario="Dormant Account Activity", flagged=True)
    return acc, cust


def _scenario_high_frequency(next_id) -> tuple[str, str]:
    cust = _make_customer(970, "Mule Network Node 7")
    acc = _make_account(970, cust)
    base = datetime.now() - timedelta(hours=20)
    for i in range(22):
        other = _make_account(980 + (i % 5), cust if i % 6 == 0 else _make_customer(980 + (i % 5), f"Mule Counterparty {i%5}"))
        ts = (base + timedelta(minutes=i * 50)).isoformat(timespec="seconds")
        _insert_tx(next_id(), acc, other, random.uniform(2000, 9000), "TRANSFER", ts, scenario="High-Frequency Transactions", flagged=True)
    return acc, cust


def seed_demo_data(force: bool = False) -> None:
    if db.get_meta("demo_data_seeded") and not force:
        return
    if force:
        reset_demo_data(reseed=False)

    _reset_buffers()
    risk_engine.ensure_default_rules()
    next_id = _tx_counter()

    baseline_accounts = []
    for i in range(N_BASELINE_CUSTOMERS):
        name = CUSTOMER_NAMES[i % len(CUSTOMER_NAMES)]
        cust = _make_customer(i, f"{name} {i}" if i >= len(CUSTOMER_NAMES) else name)
        acc = _make_account(i, cust)
        baseline_accounts.append(acc)

    _baseline_transactions(baseline_accounts, next_id)

    flagged_accounts = []
    flagged_accounts.append(_scenario_large_transaction(next_id))
    flagged_accounts.append(_scenario_structuring(next_id))
    flagged_accounts.append(_scenario_rapid_transfers(next_id))
    for a in _scenario_circular(next_id):
        flagged_accounts.append((a, None))
    flagged_accounts.append(_scenario_multi_account_network(next_id))
    flagged_accounts.append(_scenario_dormant_account(next_id))
    flagged_accounts.append(_scenario_high_frequency(next_id))

    flush_buffers()

    db.set_meta("demo_data_seeded", "1")
    db.set_meta("demo_data_seeded_at", db.now_iso())

    recompute_all_risk_scores()
    generate_alerts_and_cases()
    sync_neo4j(best_effort=True)
    audit.log_action("system-seed", "DEMO_DATA_SEEDED", "system", "aml_platform.db", None, None)


def sync_neo4j(best_effort: bool = True) -> dict | None:
    """Pushes the current SQLite dataset into Neo4j (MERGE-based, idempotent)
    so Cypher queries return the same data the rest of the platform shows.
    Neo4j is optional infrastructure: with best_effort=True (used right after
    seeding), a missing/unreachable server is silently skipped rather than
    failing the whole seed. Call with best_effort=False from an explicit
    "Sync to Neo4j" UI action, where the caller wants to see the real error."""
    from core import neo4j_client as n4j

    customers = [dict(r) for r in db.query(
        "SELECT customer_id, full_name, kyc_status, risk_level, risk_score, segment, country FROM customers")]
    accounts = [dict(r) for r in db.query(
        "SELECT account_id, customer_id, account_type, status, risk_level, risk_score, opened_date FROM accounts")]
    transactions = [dict(r) for r in db.query(
        "SELECT tx_id, sender, receiver, amount, currency, tx_type, ts, is_flagged, scenario FROM transactions")]

    try:
        counts = n4j.sync_graph_to_neo4j(customers, accounts, transactions)
        db.set_meta("neo4j_last_sync_at", db.now_iso())
        return counts
    except Exception:
        if best_effort:
            return None
        raise


def recompute_all_risk_scores() -> None:
    from core import network_intel as ni

    all_tx = ni.load_transactions_df()
    G = ni.build_graph(all_tx)
    pagerank = ni.pagerank_scores(G)
    model = risk_engine.fit_anomaly_model(all_tx)
    # Precompute the expensive graph-wide analytics ONCE and reuse across every
    # account below — recomputing cycle detection per account would be O(n) scans.
    cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G))
    clusters = ni.weakly_connected_clusters(G)
    pr_percentiles = ni.pagerank_percentiles(pagerank)

    accounts = db.query("SELECT account_id, customer_id FROM accounts")
    customer_prev = {r["customer_id"]: r["risk_score"] for r in db.query("SELECT customer_id, risk_score FROM customers")}

    account_updates = []
    customer_max = {}
    for a in accounts:
        risk = risk_engine.compute_account_risk(a["account_id"], all_tx, G, pagerank, model,
                                                  cycle_nodes, clusters, pr_percentiles)
        account_updates.append((risk["total_score"], risk["level"], a["account_id"]))
        if a["customer_id"]:
            prev = customer_max.get(a["customer_id"], (0, "LOW"))
            if risk["total_score"] >= prev[0]:
                customer_max[a["customer_id"]] = (risk["total_score"], risk["level"])

    if account_updates:
        db.executemany("UPDATE accounts SET risk_score = ?, risk_level = ? WHERE account_id = ?", account_updates)

    customer_updates = [
        (customer_prev.get(customer_id, 0), score, level, customer_id)
        for customer_id, (score, level) in customer_max.items()
    ]
    if customer_updates:
        db.executemany(
            "UPDATE customers SET prev_risk_score = ?, risk_score = ?, risk_level = ? WHERE customer_id = ?",
            customer_updates,
        )


def generate_alerts_and_cases() -> None:
    from core import network_intel as ni

    all_tx = ni.load_transactions_df()
    G = ni.build_graph(all_tx)
    pagerank = ni.pagerank_scores(G)
    model = risk_engine.fit_anomaly_model(all_tx)
    cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G))
    clusters = ni.weakly_connected_clusters(G)
    pr_percentiles = ni.pagerank_percentiles(pagerank)

    accounts = db.query("SELECT * FROM accounts WHERE risk_level IN ('HIGH', 'CRITICAL')")
    alert_n, case_n = 0, 0
    statuses = ["NEW", "NEW", "ASSIGNED", "UNDER REVIEW", "RESOLVED", "ESCALATED"]

    for acc in accounts:
        risk = risk_engine.compute_account_risk(acc["account_id"], all_tx, G, pagerank, model,
                                                  cycle_nodes, clusters, pr_percentiles)
        top_reason = risk["reasons"][0] if risk["reasons"] else "Elevated risk score"
        alert_n += 1
        alert_id = f"ALT-{20000 + alert_n}"
        status = random.choice(statuses)
        assigned = random.choice(DEMO_USERS) if status != "NEW" else None
        created = (datetime.now() - timedelta(days=random.randint(0, 25), hours=random.randint(0, 23))).isoformat(timespec="seconds")

        # Most recent transaction touching this account, for traceability
        tx_row = db.query_one(
            "SELECT tx_id FROM transactions WHERE sender = ? OR receiver = ? ORDER BY ts DESC LIMIT 1",
            (acc["account_id"], acc["account_id"]),
        )

        import json as _json
        db.execute(
            """INSERT INTO alerts (alert_id, tx_id, customer_id, account_id, alert_type, risk_score, severity, status, reasons, created_at, assigned_to)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (alert_id, tx_row["tx_id"] if tx_row else None, acc["customer_id"], acc["account_id"],
             top_reason[:60], risk["total_score"], risk["level"], status, _json.dumps(risk["reasons"]), created, assigned),
        )

        if risk["level"] == "CRITICAL" and random.random() < 0.7:
            case_n += 1
            case_id = f"CASE-{3000 + case_n}"
            investigator = random.choice(DEMO_USERS)
            case_status = random.choice(["OPEN", "INVESTIGATING", "ESCALATED", "PENDING REVIEW", "RESOLVED", "CLOSED"])
            due = (datetime.now() + timedelta(days=random.randint(1, 10))).strftime("%Y-%m-%d")
            decision, decided_at, decided_by = None, None, None
            if case_status in ("RESOLVED", "CLOSED"):
                decision = random.choice(["Confirmed Fraud", "False Positive", "Suspicious Activity", "Insufficient Evidence"])
                decided_at = db.now_iso()
                decided_by = investigator

            db.execute(
                """INSERT INTO cases (case_id, title, customer_id, account_id, alert_id, risk_score, case_type, priority,
                                       investigator, created_at, due_date, status, decision, decided_at, decided_by)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (case_id, f"{top_reason[:50]} — {acc['account_id']}", acc["customer_id"], acc["account_id"], alert_id,
                 risk["total_score"], "AML Investigation", risk["level"], investigator, created, due, case_status,
                 decision, decided_at, decided_by),
            )
            db.execute(
                "INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                (case_id, "Case opened from critical alert", created),
            )
            db.execute(
                "INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                (case_id, f"Assigned to {investigator}", created),
            )
            db.execute(
                "INSERT INTO case_notes (case_id, author, note, created_at) VALUES (?, ?, ?, ?)",
                (case_id, investigator, f"Initial triage: {top_reason}.", created),
            )
            if decision:
                db.execute(
                    "INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                    (case_id, f"Final decision recorded: {decision}", decided_at),
                )
            notif.notify(f"Case {case_id} assigned to you ({acc['account_id']})", "CASE_ASSIGNED",
                         username=investigator)

        if risk["level"] == "CRITICAL":
            notif.notify(f"New CRITICAL alert {alert_id} on {acc['account_id']} (score {risk['total_score']:.0f})",
                        "CRITICAL_ALERT", role="ADMIN")
            notif.notify(f"New CRITICAL alert {alert_id} on {acc['account_id']} (score {risk['total_score']:.0f})",
                        "CRITICAL_ALERT", role="AML_MANAGER")


def reset_demo_data(reseed: bool = True) -> None:
    for table in ("transactions", "alerts", "cases", "case_notes", "case_evidence", "case_timeline",
                  "accounts", "customers", "notifications", "rules"):
        db.execute(f"DELETE FROM {table}")
    for key in ("demo_data_seeded", "demo_data_seeded_at"):
        db.execute("DELETE FROM meta WHERE key = ?", (key,))
    if reseed:
        seed_demo_data(force=False)
