"""
Network Intelligence — graph construction and analysis over the account/
transaction relationship graph.

Uses NetworkX as the always-available engine. If a live Neo4j instance is
configured (see core/neo4j_client.py) it can be used as an alternative
backend for the same relationship data; NetworkX remains the default so the
platform works fully with zero external infrastructure.
"""

import networkx as nx
import pandas as pd

from core import db


def load_transactions_df() -> pd.DataFrame:
    rows = db.query("SELECT * FROM transactions")
    if not rows:
        return pd.DataFrame(columns=["tx_id", "sender", "receiver", "amount", "tx_type", "ts", "is_fraud", "risk_score"])
    return pd.DataFrame([dict(r) for r in rows])


def build_graph(tx_df: pd.DataFrame = None) -> nx.DiGraph:
    if tx_df is None:
        tx_df = load_transactions_df()
    G = nx.DiGraph()
    for _, r in tx_df.iterrows():
        s, rcv = r["sender"], r["receiver"]
        ts = pd.to_datetime(r.get("ts"), errors="coerce")
        G.add_node(s)
        G.add_node(rcv)
        if G.has_edge(s, rcv):
            e = G[s][rcv]
            e["amount"] += float(r["amount"])
            e["count"] += 1
            if pd.notna(ts):
                e["first_ts"] = ts if e["first_ts"] is None else min(e["first_ts"], ts)
                e["last_ts"] = ts if e["last_ts"] is None else max(e["last_ts"], ts)
        else:
            G.add_edge(s, rcv, amount=float(r["amount"]), count=1, tx_id=r["tx_id"],
                       first_ts=ts if pd.notna(ts) else None, last_ts=ts if pd.notna(ts) else None)
    return G


def pagerank_scores(G: nx.DiGraph) -> dict:
    if G.number_of_nodes() == 0:
        return {}
    try:
        return nx.pagerank(G, weight="amount")
    except Exception:
        return {n: 0.0 for n in G.nodes}


def _candidate_cycles(G: nx.DiGraph, max_len: int, min_len: int, scan_limit: int) -> list[list[str]]:
    raw = []
    try:
        gen = nx.simple_cycles(G, length_bound=max_len)
    except TypeError:
        gen = nx.simple_cycles(G)
    for c in gen:
        if min_len <= len(c) <= max_len:
            raw.append(c)
        if len(raw) >= scan_limit:
            break
    return raw


def detect_cycles(G: nx.DiGraph, max_len: int = 6, limit: int = 200, min_len: int = 3,
                   max_span_days: float = 14.0, max_amount_ratio: float = 4.0) -> list[list[str]]:
    """Directed cycles of min_len..max_len hops that plausibly represent a
    genuine 'layering' pattern — funds moving through a chain of accounts and
    returning to an earlier one — as opposed to a topological coincidence.

    A purely topological cycle search is not enough: any moderately-connected
    transaction graph accumulates many *coincidental* cycles (A pays B in
    January, B happens to pay C in March, C happens to pay A in June — three
    unrelated relationships that only look like a loop on paper). To count as
    suspicious here, every hop's transactions must additionally fall within a
    tight time window (`max_span_days`) of each other AND carry roughly
    consistent amounts (`max_amount_ratio` between the smallest and largest
    hop) — the actual signature of value being deliberately walked around a
    loop, not unrelated day-to-day activity that happens to close a triangle.
    """
    candidates = _candidate_cycles(G, max_len, min_len, scan_limit=limit * 8)

    qualified = []
    for c in candidates:
        hop_amounts, timestamps, ok = [], [], True
        for i in range(len(c)):
            u, v = c[i], c[(i + 1) % len(c)]
            data = G.get_edge_data(u, v)
            if not data:
                ok = False
                break
            hop_amounts.append(data.get("amount", 0))
            if data.get("first_ts") is not None:
                timestamps.append(data["first_ts"])
            if data.get("last_ts") is not None:
                timestamps.append(data["last_ts"])
        if not ok or not hop_amounts or min(hop_amounts) <= 0:
            continue
        if timestamps:
            span_days = (max(timestamps) - min(timestamps)).total_seconds() / 86400
            if span_days > max_span_days:
                continue
        if (max(hop_amounts) / min(hop_amounts)) > max_amount_ratio:
            continue
        qualified.append(c)
        if len(qualified) >= limit:
            break
    return qualified


def nodes_in_cycles(cycles: list[list[str]]) -> set:
    s = set()
    for c in cycles:
        s.update(c)
    return s


def weakly_connected_clusters(G: nx.DiGraph, min_size: int = 4) -> list[set]:
    clusters = [c for c in nx.weakly_connected_components(G) if len(c) >= min_size]
    clusters.sort(key=len, reverse=True)
    return clusters


def account_features(G: nx.DiGraph, account_id: str) -> dict:
    if account_id not in G:
        return {"in_degree": 0, "out_degree": 0, "in_amount": 0.0, "out_amount": 0.0, "neighbors": 0}
    in_amount = sum(d.get("amount", 0) for _, _, d in G.in_edges(account_id, data=True))
    out_amount = sum(d.get("amount", 0) for _, _, d in G.out_edges(account_id, data=True))
    neighbors = len(set(G.predecessors(account_id)) | set(G.successors(account_id)))
    return {
        "in_degree": G.in_degree(account_id),
        "out_degree": G.out_degree(account_id),
        "in_amount": in_amount,
        "out_amount": out_amount,
        "neighbors": neighbors,
    }


def related_entities(G: nx.DiGraph, account_id: str) -> dict:
    if account_id not in G:
        return {"senders_to_me": [], "receivers_from_me": []}
    return {
        "senders_to_me": list(G.predecessors(account_id)),
        "receivers_from_me": list(G.successors(account_id)),
    }


def find_paths(G: nx.DiGraph, source: str, target: str, max_hops: int = 5, limit: int = 20) -> list[list[str]]:
    if source not in G or target not in G:
        return []
    paths = []
    try:
        for p in nx.all_simple_paths(G, source, target, cutoff=max_hops):
            paths.append(p)
            if len(paths) >= limit:
                break
    except nx.NetworkXNoPath:
        pass
    return paths


def path_detail(G: nx.DiGraph, path: list[str]) -> list[dict]:
    hops = []
    for i in range(len(path) - 1):
        u, v = path[i], path[i + 1]
        data = G.get_edge_data(u, v) or {}
        hops.append({"from": u, "to": v, "amount": data.get("amount", 0), "tx_count": data.get("count", 0)})
    return hops


def money_flow_tree(G: nx.DiGraph, source: str, hops: int = 3, direction: str = "out") -> list[dict]:
    """BFS flow of funds outward (or inward) from a source account, hop by hop -
    used for the Money Flow / layering visualization."""
    flow = []
    frontier = {source}
    visited = {source}
    for depth in range(1, hops + 1):
        next_frontier = set()
        for node in frontier:
            edges = G.out_edges(node, data=True) if direction == "out" else G.in_edges(node, data=True)
            for u, v, data in edges:
                other = v if direction == "out" else u
                flow.append({
                    "hop": depth,
                    "from": u if direction == "out" else other,
                    "to": v if direction == "out" else node,
                    "amount": data.get("amount", 0),
                    "count": data.get("count", 1),
                })
                if other not in visited:
                    next_frontier.add(other)
                    visited.add(other)
        frontier = next_frontier
        if not frontier:
            break
    return flow


def pagerank_percentiles(pagerank: dict) -> dict:
    """Precomputes each node's PageRank rank-percentile (0 = most central)
    once, so per-account risk scoring doesn't re-sort the whole dict."""
    if not pagerank:
        return {}
    ranked = sorted(pagerank.items(), key=lambda kv: kv[1], reverse=True)
    n = len(ranked)
    return {node: (i / n * 100) for i, (node, _) in enumerate(ranked)}


def graph_summary(G: nx.DiGraph) -> dict:
    cycles = detect_cycles(G)
    clusters = weakly_connected_clusters(G)
    return {
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
        "cycles": len(cycles),
        "cycle_accounts": len(nodes_in_cycles(cycles)),
        "clusters": len(clusters),
        "largest_cluster": len(clusters[0]) if clusters else 0,
    }
