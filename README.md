# AML Intelligence Platform

An enterprise-style Anti-Money Laundering & Financial Crime Investigation platform: transaction monitoring, risk scoring, alerting, case management, network intelligence and AI-assisted investigation, built on Streamlit + SQLite + NetworkX (with optional Neo4j).

![Python](https://img.shields.io/badge/python-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=for-the-badge&logo=Streamlit&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-018bff?style=for-the-badge&logo=neo4j&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-07405E?style=for-the-badge&logo=sqlite&logoColor=white)
![scikit--learn](https://img.shields.io/badge/scikit--learn-F7931E?style=for-the-badge&logo=scikitlearn&logoColor=white)
![Docker](https://img.shields.io/badge/docker-%230db7ed.svg?style=for-the-badge&logo=docker&logoColor=white)

> **All data in this deployment is synthetic/demo data**, generated on first run and clearly labeled throughout the UI. No real financial records, customers, or accounts are involved. This is a demonstration platform — see *Known Limitations* before considering any production use.

---

## What this is

The original project was a single-file Streamlit dashboard over a PaySim CSV sample. It has been rebuilt into a modular, role-based investigation platform while **preserving the original PaySim analytics** (now a collapsible section inside Command Center) and the **original Gemini-powered chatbot** (now grounded in real application data instead of freeform chat).

Workflow: **Login → Command Center → Entity Search → Risk Review → Alert → Investigation → Network Analysis → Case → Decision → Report → Audit Trail.**

## Modules

| Area | Page(s) | What it does |
|---|---|---|
| Command Center | `pages/command_center.py` | Executive KPIs, detection trend charts, + legacy PaySim bulk analytics |
| Investigation | `pages/entity_search.py`, `customer_360.py`, `transaction_investigation.py` | Central search by Customer/Account/Transaction/Alert/Case ID → full Entity Investigation Profile; Customer & Account 360; transaction-level drill-down |
| Alerts | `pages/alert_center.py` | Inbox, critical queue, analytics; assign/escalate/resolve/false-positive |
| Cases | `pages/case_management.py` | My/All/Escalated/Closed cases; full investigation workspace (summary, transactions, network, notes, evidence upload, timeline, final decision) |
| Network Intelligence | `pages/network_intelligence.py`, `cypher_explorer.py` | Interactive transaction graph, suspicious (WCC) clusters, money-flow Sankey, path analysis (NetworkX); Cypher Query Explorer running the same analyses as real parameterized Cypher against Neo4j (Admin/Manager) |
| AI Intelligence | `pages/ai_assistant.py`, `chatbot.py` | Data-grounded investigation chat + AI fraud explanation generator (Gemini, with local fallback when no API key) |
| Detection Engine | `pages/rules_engine.py` | Configurable rules, composite risk-score weights, anomaly (Isolation Forest) model status |
| Compliance | `pages/kyc_risk.py`, `reports.py`, `notifications.py` | Portfolio KYC/risk register, CSV/Excel/PDF report generation, notification center |
| Administration | `pages/admin_users.py`, `audit_logs.py`, `system_health.py`, `data_ingestion.py` | Users & RBAC, append-only audit trail, system health, validated CSV/Excel transaction import |

## Risk Scoring

`core/risk_engine.py` combines four independently-computed components into one 0–100 score:

```
Overall Risk Score = w_rule·RuleScore + w_behavioral·BehavioralScore + w_ml·MLScore + w_network·NetworkScore
```

- **Rule-based** — configurable threshold rules (large transaction, velocity, structuring, dormant reactivation, multi-account fan-out, circular flow).
- **Behavioral** — statistical (z-score) deviation from an account's own transaction history.
- **ML anomaly** — a scikit-learn Isolation Forest fitted on amount/timing features across the transaction population. This is a lightweight, honestly-labeled anomaly *heuristic*, not a validated production fraud model.
- **Network** — PageRank centrality, cluster membership, and circular-flow (layering) detection over the account graph.

A confirmed CRITICAL/HIGH-severity rule sets a floor on the final score (a genuine circular flow is inherently critical, regardless of what the other three components say). Cycle detection additionally requires hop timestamps to fall within a tight window and hop amounts to be consistent — a plain topological cycle search flags far too many coincidental relationships in any real transaction graph.

Weights and rule thresholds are editable from **Detection Engine** (Admin/AML Manager only).

## Neo4j / Cypher Integration

`core/neo4j_client.py` centralizes the platform's single Neo4j driver and every reusable, **parameterized** Cypher query — no query is ever built by concatenating user input into Cypher text. Neo4j is optional infrastructure: the platform's default graph analytics run on NetworkX (`core/network_intel.py`) and every page works fully without Neo4j; when a server is reachable, Cypher-backed relationship panels and the **Cypher Query Explorer** activate automatically.

**Schema** (mirrors the SQLite data, reusing the `Account`/`TRANSACTS` naming already used in this app's Cypher hints):

```
(:Customer {customer_id, full_name, kyc_status, risk_level, risk_score, segment, country})
(:Account  {account_id, account_type, status, risk_level, risk_score, opened_date})
(:Customer)-[:OWNS]->(:Account)
(:Account)-[:TRANSACTS {tx_id, amount, currency, tx_type, ts, is_flagged, scenario}]->(:Account)
```

**Sync**: `core/demo_data.sync_neo4j()` MERGE-syncs SQLite → Neo4j (idempotent, batched via `UNWIND`). It runs automatically after seeding, after a risk-score recompute, and after a data import; it can also be triggered manually from **Administration → System Health → Sync SQLite Data to Neo4j**.

**Query functions** (`core/neo4j_client.py`): `get_customer_relationships`, `get_account_relationships`, `get_transaction_history`, `get_connected_accounts`, `get_transaction_network`, `get_money_flow`, `find_suspicious_paths`, `find_circular_transactions`, `find_highly_connected_accounts`, `calculate_network_risk_indicators`, `get_related_entities`. Hop counts in variable-length paths (`*1..N`) are the one value ever written into query text directly — Cypher doesn't accept a parameter there — and are always coerced through `int()` and clamped to a fixed range first, so nothing resembling injected Cypher can reach a query.

**Where it shows up**: Entity Search and Customer/Account 360 (a "Network Relationships (Neo4j)" panel per account), Alert Center (an opt-in "Show Network" button per alert), Case Management (the case workspace's Network tab), and the **Cypher Query Explorer** page (Admin/AML Manager only — predefined, parameter-driven queries with the actual Cypher shown for transparency; Admins additionally get a read-only-enforced ad-hoc query box).

## Roles

| Role | Demo login | Can do |
|---|---|---|
| Administrator | `admin` / `Admin@12345` | Everything, including user management |
| AML Manager | `manager` / `Manager@12345` | Dashboards, alerts, assign/escalate cases, reports, audit log |
| AML Analyst | `analyst` / `Analyst@12345` | Investigate, create cases, notes/evidence, update case status |
| Investigator | `investigator` / `Investigator@12345` | Work assigned cases, notes/evidence, recommend outcomes |
| Viewer / Auditor | `viewer` / `Viewer@12345` | Read-only across dashboards, alerts, reports, audit log |

Self-service sign-up (Login screen → Sign up tab) always creates a Viewer account; an Administrator must upgrade the role from **Administration → Users & Roles**.

---

## Quick Start (Local Python)

```bash
pip install -r requirements.txt
streamlit run dashboard.py
```

Open **http://localhost:8501**. The database (`aml_platform.db`, SQLite) and demo dataset are created automatically on first run — this takes roughly 10–20 seconds (fitting the anomaly model + computing risk for every seeded account).

Optional: set `GEMINI_API_KEY` in `.env` for the AI Investigation Assistant to use live Gemini responses; without it, the assistant falls back to a local keyword-based responder for general AML questions (data-grounded Q&A still works, just without the LLM's phrasing).

## Quick Start (Docker)

```bash
docker-compose up --build
```

Access the platform at **http://localhost:8501**; a local Neo4j instance is also started (`bolt://neo4j:7687`, user `neo4j`, password `aml_password123` — matches the `NEO4J_*` env vars docker-compose passes to the app container). Sync the demo data into it from **Administration → System Health**, then explore it from the **Cypher Query Explorer**. The platform's own network analytics run on NetworkX and do **not** require Neo4j to function.

---

## Project Structure

```
core/
  db.py              SQLite schema + query/execute helpers
  auth.py            Argon2 password hashing, RBAC, sessions, lockout
  audit.py           Append-only audit log
  demo_data.py        Synthetic customers/accounts/transactions/alerts/cases seeder
  risk_engine.py      Rule + behavioral + ML + network composite risk scoring
  network_intel.py    NetworkX: graph construction, cycle/cluster/path/money-flow analysis
  neo4j_client.py      Centralized Neo4j driver + parameterized Cypher query layer + sync
  profile.py          Account/Customer 360 profile builder (shared across pages)
  reports.py          CSV/Excel/PDF report generation
  notifications.py    In-app notification center
  ui.py                Shared theme, auth gate, sidebar, badges, formatting
pages/                 One file per module (see table above)
dashboard.py            Entry point: auth wall + role-aware navigation + AI FAB
chatbot.py               Gemini integration, now data-grounded
style.css                 Original glassmorphism theme + new badges/cards
users.json                 Legacy pre-upgrade users — imported once, then Argon2-upgraded on first login
```

## Database

Everything except graph analytics lives in a single SQLite file, `aml_platform.db` (created automatically): `users`, `customers`, `accounts`, `transactions`, `alerts`, `cases`, `case_notes`, `case_evidence`, `case_timeline`, `audit_log`, `rules`, `notifications`, `reports`, `meta`. See `core/db.py` for the full schema.

## Environment Variables

| Variable | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | No | Enables live Gemini responses in the AI Assistant (falls back to a local responder otherwise) |
| `NEO4J_URI` | No | Bolt URI, e.g. `bolt://localhost:7687` (default if unset) |
| `NEO4J_USERNAME` | No | Neo4j username (default `neo4j`; `NEO4J_USER` also accepted for backward compatibility with the existing docker-compose setup) |
| `NEO4J_PASSWORD` | No | Neo4j password — never hard-coded in source, read only from the environment |
| `NEO4J_DATABASE` | No | Target database name (default `neo4j`) |

---

## Test Scenarios

The seeded demo data deliberately includes seven suspicious-activity archetypes so every module has real signal to work with: a large single transaction, a structuring/smurfing pattern, rapid transfers, a 4-account circular flow, a 9-feeder fan-in/layering-out network, a dormant account reactivation, and a high-frequency mule-like account. Try:

1. Log in as `analyst`. Go to **Entity Search**, search an account from Command Center's risk-sorted list (or a `CUS-`/`ACC-` ID), review the Entity Investigation Profile, click **Start Investigation**.
2. Go to **Network Intelligence → Suspicious Clusters** and **→ Money Flow** to see the fan-in/layering pattern visually.
3. Log in as `manager`, open **Alert Center**, assign/escalate a CRITICAL alert.
4. Log in as `investigator`, open the assigned case in **Case Management**, add a note, upload evidence, record a final decision.
5. Log in as `admin`, adjust risk weights in **Detection Engine**, recompute scores, and review **Audit Logs** for every action taken above.
6. Log in as `admin`, sync Neo4j from **System Health**, then open **Cypher Query Explorer** and run *Circular Transactions* (finds the 4-account ring) and *Money Flow* on `ACC-100930` (traces the ring hop by hop) — both against real Cypher, not mocked data.

## Known Limitations

- **Demo/synthetic data only** — no real banking integration; PaySim CSV support is preserved as a legacy bulk-analytics section.
- **ML anomaly model** is a lightweight, unsupervised Isolation Forest over two features (amount, hour) — a genuine detection signal, but not a validated, production-grade fraud model.
- **WCC cluster detection** is component-based (reachability), not density-based community detection — it can under-flag tight subgroups embedded in a larger connected population. A future iteration should use modularity-based community detection (e.g. Louvain, available in NetworkX) for tighter cluster identification.
- **Neo4j is optional** — the platform's default risk-scoring and Network Intelligence page run on NetworkX in-process (fast, no external dependency); when a Neo4j server is reachable it powers a genuinely separate, real Cypher-backed relationship layer (Entity Search/360/Alerts/Cases panels, Cypher Query Explorer), synced from the same SQLite dataset. It is not (yet) the execution path for the automated risk score itself.
- **`find_circular_transactions` is deliberately unfiltered** — every raw candidate cycle Cypher finds is returned (with hop count, time span and amount range) for analyst judgment, per design; it will include coincidental cycles in a densely-connected graph, same as any topological cycle search.
- **No regulatory compliance claim** — this platform implements AML *workflow and analytics patterns* for demonstration; it is not certified against any regulatory framework (BSA/AML, FATF, etc.) and should not be represented as such.
- **Single-writer SQLite** — fine for a demo/small-team deployment; a real multi-analyst production deployment would need a networked RDBMS.

## Future Improvements

- Community-detection-based cluster scoring (Louvain/modularity) instead of raw WCC size.
- Per-rule alert attribution (currently alerts store the combined reason list, not a clean rule→alert join) to make Rules Engine false-positive-rate tracking exact rather than a live re-evaluation proxy.
- Offer Neo4j as an alternative execution path to NetworkX for the automated risk score itself on very large transaction volumes (today it powers the separate Cypher relationship/Explorer layer only).
- Scheduled/streaming ingestion instead of manual CSV/Excel import.
