"""Network Intelligence — interactive transaction graph, suspicious cluster
detection, money-flow visualization and path analysis between two entities."""

import networkx as nx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import ui, db, profile
from core import network_intel as ni

ui.guard("investigate", "Network Intelligence")
ui.hero_banner(
    eyebrow="GRAPH ANALYTICS",
    title="Network Intelligence",
    subtitle="Trace relationships, circular fund flows and layering patterns across the transaction graph.",
)

all_tx, G, pagerank, model = ui.get_engine_context()
colors = ui.plot_colors()

# Shared with every chart on this page so risk severity always reads as the
# same color everywhere in the app (risk badges, the network graph, the
# money-flow diagram) instead of each chart inventing its own scale.
_RISK_COLOR_KEY = {"CRITICAL": "danger", "HIGH": "warning", "MEDIUM": "secondary", "LOW": "safe"}


def risk_level_color(level: str) -> str:
    key = _RISK_COLOR_KEY.get((level or "LOW").upper(), "safe")
    if key == "safe" and st.session_state.get("theme") == "dark":
        # PLOT_COLORS_DARK["safe"] (#475569) is tuned to read as muted body
        # text against a dark *chip* background (risk badges elsewhere in
        # the app) — used as a filled node/link on the network graph's own
        # dark canvas, it's nearly the same color as the background, which
        # washes out most of the chart since LOW is the common case. Chart
        # fills need a lighter neutral than chip text does.
        return "#94A3B8"
    return colors[key]


def hex_to_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha})"


# Plotly bakes the figure's text into a fixed color at render time — it can't
# read the page's CSS variables — so the theme's actual text color is
# mirrored here once and reused by every chart below instead of the low-
# contrast "safe" gray the charts used to fall back on.
chart_text_color = "#EEF2FF" if st.session_state.get("theme") == "dark" else "#0F1729"

tab_net, tab_clusters, tab_flow, tab_path = st.tabs([
    ":material/hub: Transaction Network", ":material/group_work: Suspicious Clusters",
    ":material/waterfall_chart: Money Flow", ":material/route: Path Analysis",
])

# ---------------------------------------------------------------------------
# Transaction network graph
# ---------------------------------------------------------------------------

with tab_net:
    c_l, c_r = st.columns([3, 1])
    with c_r:
        mode = st.selectbox("Show", ["All", "Flagged Only", "High Risk Accounts"])
        max_nodes = st.slider("Max nodes", 20, 300, 120)
        highlight = st.text_input("Highlight account")

    risk_map = {r["account_id"]: (r["risk_level"], r["risk_score"]) for r in db.query("SELECT account_id, risk_level, risk_score FROM accounts")}

    if mode == "Flagged Only":
        sub_tx = all_tx[all_tx["is_flagged"] == 1]
        H = ni.build_graph(sub_tx)
    elif mode == "High Risk Accounts":
        high_risk = {k for k, v in risk_map.items() if v[0] in ("HIGH", "CRITICAL")}
        H = G.subgraph([n for n in G.nodes if n in high_risk or any(nb in high_risk for nb in G.neighbors(n))]).copy()
    else:
        H = G

    nodes = list(H.nodes)[:max_nodes]
    H = H.subgraph(nodes).copy()

    if H.number_of_nodes() == 0:
        ui.empty_state("No nodes to display for this view.")
    else:
        pos = nx.spring_layout(H, seed=42, k=0.9)
        ex, ey = [], []
        for u, v in H.edges():
            x0, y0 = pos[u]; x1, y1 = pos[v]
            ex += [x0, x1, None]; ey += [y0, y1, None]

        node_list = list(H.nodes())
        nxx = [pos[n][0] for n in node_list]
        nyy = [pos[n][1] for n in node_list]

        def node_color(n):
            if n == highlight.strip().upper():
                return "#ffffff"
            return risk_level_color(risk_map.get(n, ("LOW", 0))[0])

        ncolors = [node_color(n) for n in node_list]
        nsizes = [10 + H.in_degree(n) * 3 for n in node_list]
        ntexts = [f"{n}<br>Risk: {risk_map.get(n, ('N/A', 0))[0]}<br>In:{H.in_degree(n)} Out:{H.out_degree(n)}" for n in node_list]

        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", line=dict(width=0.8, color="rgba(150,150,150,0.3)"), hoverinfo="none"))
        fig.add_trace(go.Scatter(x=nxx, y=nyy, mode="markers+text", marker=dict(size=nsizes, color=ncolors, line=dict(width=1, color="#0a0e1a")),
                                  text=[n[:9] for n in node_list], textfont=dict(size=7, color=chart_text_color),
                                  textposition="top center", hovertext=ntexts, hoverinfo="text"))
        fig.update_layout(showlegend=False, height=560, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(8,12,24,1)",
                           margin=dict(t=10, b=10, l=10, r=10),
                           xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
                           yaxis=dict(showgrid=False, zeroline=False, showticklabels=False))
        with c_l:
            st.plotly_chart(fig, use_container_width=True)
        with c_r:
            st.metric("Nodes", H.number_of_nodes())
            st.metric("Edges", H.number_of_edges())
            st.markdown("🔴 Critical &nbsp; 🟠 High &nbsp; 🟣 Medium &nbsp; ⚪ Low", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Suspicious clusters (WCC)
# ---------------------------------------------------------------------------

with tab_clusters:
    min_size = st.slider("Minimum cluster size", 2, 15, 4)
    clusters = ni.weakly_connected_clusters(G, min_size=min_size)
    st.caption(f"{len(clusters)} clusters with ≥ {min_size} connected accounts")
    for i, cluster in enumerate(clusters[:20]):
        members = list(cluster)
        levels = [risk_map.get(m, ("LOW", 0))[0] for m in members]
        crit_count = sum(1 for l in levels if l in ("HIGH", "CRITICAL"))
        with st.expander(f"Cluster {i+1} — {len(members)} accounts · {crit_count} high/critical risk"):
            st.write(", ".join(members[:40]))
            sub = G.subgraph(members)
            st.caption(f"Internal edges: {sub.number_of_edges()} · Total volume: "
                       f"{ui.fmt_money(sum(d.get('amount', 0) for _, _, d in sub.edges(data=True)))}")

# ---------------------------------------------------------------------------
# Money flow
# ---------------------------------------------------------------------------

with tab_flow:
    accounts_list = sorted(G.nodes)
    if not accounts_list:
        ui.empty_state("No accounts available.")
    else:
        mf1, mf2, mf3 = st.columns(3)
        with mf1:
            source = st.selectbox("Source account", accounts_list)
        with mf2:
            hops = st.slider("Hops (layers)", 1, 5, 3)
        with mf3:
            direction = st.radio("Direction", ["out", "in"], horizontal=True, format_func=lambda x: "Outbound (money leaving)" if x == "out" else "Inbound (money arriving)")

        flow = ni.money_flow_tree(G, source, hops, direction)
        if not flow:
            ui.empty_state(f"No {direction}bound flow found for {source} within {hops} hops.")
        else:
            fdf = pd.DataFrame(flow)
            st.dataframe(fdf, use_container_width=True, hide_index=True)

            # money_flow_tree is a BFS outward from `source`, so almost every
            # edge moves strictly forward one hop at a time — except that a
            # *real* circular flow (money eventually routed back to an
            # account already visited) is precisely the layering pattern
            # this platform exists to catch, and it shows up here as an edge
            # back into an earlier layer. A Sankey diagram can only draw a
            # clean left-to-right DAG; forcing a back-edge into one used to
            # render as an uncontrolled loop that swallowed the whole chart
            # (see the "big loop + overlapping labels" bug this replaces).
            # So that edge is pulled out and surfaced as a direct callout
            # instead — arguably more useful to an investigator than a
            # tangled diagram would have been anyway.
            layer = {source: 0}
            for _, row in fdf.sort_values("hop").iterrows():
                layer.setdefault(row["to"], row["hop"])
            fdf["from_layer"] = fdf["from"].map(layer)
            fdf["to_layer"] = fdf["to"].map(layer)
            tree_edges = fdf[fdf["to_layer"] > fdf["from_layer"]]
            cycle_edges = fdf[fdf["to_layer"] <= fdf["from_layer"]]

            if tree_edges.empty:
                ui.empty_state("Every discovered edge routes back to an already-visited account — see the circular-flow alert below.")
            else:
                labels = sorted(set(tree_edges["from"]) | set(tree_edges["to"]))
                idx = {l: i for i, l in enumerate(labels)}
                max_layer = max(layer.values()) or 1

                # Explicit per-hop columns (arrangement="fixed") instead of
                # Plotly's automatic placement, which is free to reorder
                # nodes and was the other half of the tangled-diagram bug —
                # a fixed grid is what makes this read as a deliberate,
                # board-ready flow diagram rather than a hairball.
                by_layer: dict[int, list[str]] = {}
                for l in labels:
                    by_layer.setdefault(layer[l], []).append(l)
                node_x, node_y = [0.0] * len(labels), [0.0] * len(labels)
                for depth, members in by_layer.items():
                    x = 0.001 if depth == 0 else min(0.999, depth / max_layer)
                    n = len(members)
                    for i, m in enumerate(sorted(members)):
                        node_x[idx[m]] = x
                        node_y[idx[m]] = 0.001 if n == 1 else 0.001 + i * (0.998 / (n - 1))

                node_colors = [risk_level_color(risk_map.get(l, ("LOW", 0))[0]) for l in labels]
                link_colors = [hex_to_rgba(risk_level_color(risk_map.get(t, ("LOW", 0))[0]), 0.5) for t in tree_edges["to"]]

                sankey = go.Figure(go.Sankey(
                    arrangement="fixed",
                    textfont=dict(color=chart_text_color, size=12, family="Inter, sans-serif"),
                    node=dict(label=labels, color=node_colors, x=node_x, y=node_y,
                              pad=16, thickness=16, line=dict(width=0.5, color="rgba(255,255,255,0.3)")),
                    link=dict(source=[idx[r] for r in tree_edges["from"]], target=[idx[r] for r in tree_edges["to"]],
                              value=tree_edges["amount"], color=link_colors, customdata=tree_edges["count"],
                              hovertemplate="%{source.label} → %{target.label}<br>$%{value:,.0f} · %{customdata} txn(s)<extra></extra>"),
                ))
                max_col = max(len(v) for v in by_layer.values())
                sankey.update_layout(
                    height=max(380, min(700, 140 + 70 * max_col)),
                    margin=dict(t=10, b=10, l=6, r=6),
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(color=chart_text_color, size=12, family="Inter, sans-serif"),
                )
                st.plotly_chart(sankey, use_container_width=True)

            if len(cycle_edges):
                back = cycle_edges.iloc[0]
                st.error(
                    f":material/repeat: **Circular flow detected** — {ui.fmt_money(back['amount'])} routed from "
                    f"**{back['from']}** back to **{back['to']}**, an account already earlier in this trace "
                    f"(hop {back['to_layer']}). This is a classic layering signature; it's excluded from the "
                    f"diagram above (a Sankey can't represent a loop) but warrants direct investigation."
                )

            concentration = fdf.groupby("to")["amount"].sum().sort_values(ascending=False) if direction == "out" else fdf.groupby("from")["amount"].sum().sort_values(ascending=False)
            if len(concentration) and concentration.iloc[0] > concentration.sum() * 0.5:
                st.warning(f":material/warning: Fund concentration detected: **{concentration.index[0]}** accounts for "
                          f"{concentration.iloc[0] / concentration.sum() * 100:.0f}% of this flow.")

# ---------------------------------------------------------------------------
# Path analysis
# ---------------------------------------------------------------------------

with tab_path:
    accounts_list = sorted(G.nodes)
    if len(accounts_list) < 2:
        ui.empty_state("Not enough accounts to analyze paths.")
    else:
        p1, p2, p3 = st.columns(3)
        with p1:
            src = st.selectbox("From account", accounts_list, key="path_src")
        with p2:
            dst = st.selectbox("To account", accounts_list, index=min(1, len(accounts_list) - 1), key="path_dst")
        with p3:
            max_hops = st.slider("Max hops", 2, 8, 5)

        if st.button(":material/route: Find Paths", type="primary"):
            paths = ni.find_paths(G, src, dst, max_hops=max_hops)
            if not paths:
                st.warning("No path found between these accounts within the hop limit.")
            else:
                st.success(f"Found {len(paths)} path(s).")
                for i, p in enumerate(paths[:10]):
                    hops_detail = ni.path_detail(G, p)
                    risk_levels = [risk_map.get(n, ("LOW", 0))[0] for n in p]
                    st.markdown(f"**Path {i+1}** — {len(p)-1} hops: " + " → ".join(p))
                    hdf = pd.DataFrame(hops_detail)
                    hdf["risk_of_destination"] = [risk_map.get(h["to"], ("LOW", 0))[0] for h in hops_detail]
                    st.dataframe(hdf, use_container_width=True, hide_index=True)
                    if any(l in ("HIGH", "CRITICAL") for l in risk_levels):
                        st.caption(":material/warning: This path passes through at least one high/critical risk account.")
