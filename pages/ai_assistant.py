"""AI AML Investigation Assistant — chat grounded in the account/case
currently selected, plus an AI Fraud Explanation generator for any account."""

import streamlit as st

from core import ui, auth, db, profile, risk_engine
from chatbot import get_gemini_response, DISCLAIMER

ui.guard("investigate", "AI Investigation Assistant")
ui.page_header("AI Investigation Assistant", "Data-grounded AI decision support. Never a substitute for analyst judgment.")
st.info(f":material/info: {DISCLAIMER}")

all_tx, G, pagerank, model = ui.get_engine_context()

tab_chat, tab_explain = st.tabs([":material/forum: Investigation Chat", ":material/psychology: AI Fraud Explanation"])

# ---------------------------------------------------------------------------
# Grounded chat
# ---------------------------------------------------------------------------

with tab_chat:
    accounts = [r["account_id"] for r in db.query("SELECT account_id FROM accounts ORDER BY risk_score DESC")]
    ground_account = st.selectbox("Ground this conversation in an account (optional)", ["None"] + accounts)

    context = None
    if ground_account != "None":
        prof = profile.account_profile(ground_account, all_tx, G, pagerank, model)
        if prof:
            context = {
                "account_id": prof["account"]["account_id"],
                "customer_name": prof["customer"]["full_name"] if prof["customer"] else None,
                "risk_score": prof["risk"]["total_score"],
                "risk_level": prof["risk"]["level"],
                "why_flagged": "; ".join(prof["risk"]["reasons"]),
                "total_transactions": prof["summary"]["total_tx"],
                "suspicious_transactions": prof["summary"]["suspicious_count"],
                "connected_accounts": prof["network"]["neighbors"],
                "circular_flow_detected": prof["network"]["in_cycle"],
                "open_alerts": len(prof["alerts"]),
                "open_cases": len(prof["cases"]),
            }
            st.caption(f"Grounded in {ground_account} — risk {prof['risk']['total_score']:.0f} ({prof['risk']['level']})")

    if "ai_page_history" not in st.session_state:
        st.session_state.ai_page_history = []

    qc1, qc2, qc3, qc4 = st.columns(4)
    quick = None
    with qc1:
        if st.button("Why was this flagged?", use_container_width=True):
            quick = "Why was this account flagged? Summarize the key risk indicators."
    with qc2:
        if st.button("Summarize case history", use_container_width=True):
            quick = "Summarize this account's alert and case history."
    with qc3:
        if st.button("Explain the network", use_container_width=True):
            quick = "Explain this account's position in the transaction network and any suspicious relationships."
    with qc4:
        if st.button("Suggest next steps", use_container_width=True):
            quick = "What investigative next steps would you recommend for this account?"

    for m in st.session_state.ai_page_history:
        with st.chat_message(m["role"]):
            st.write(m["content"])

    user_input = st.chat_input("Ask about this account, its risk, or its network...") or quick
    if user_input:
        if ground_account == "None" and not st.session_state.ai_page_history:
            st.warning("Tip: select an account above to ground the assistant in real data before asking specific questions.")
        st.session_state.ai_page_history.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.write(user_input)
        with st.chat_message("assistant"):
            with st.spinner("Analyzing application data..."):
                reply = get_gemini_response(st.session_state.ai_page_history[:-1], user_input, context=context)
                st.write(reply)
        st.session_state.ai_page_history.append({"role": "assistant", "content": reply})
        st.rerun()

# ---------------------------------------------------------------------------
# AI Fraud Explanation
# ---------------------------------------------------------------------------

with tab_explain:
    accounts = [r["account_id"] for r in db.query("SELECT account_id FROM accounts WHERE risk_level IN ('HIGH','CRITICAL') ORDER BY risk_score DESC")]
    if not accounts:
        ui.empty_state("No high-risk accounts to explain right now.")
    else:
        selected = st.selectbox("Select a high-risk account", accounts)
        prof = profile.account_profile(selected, all_tx, G, pagerank, model)
        risk = prof["risk"]

        st.markdown(f"### {selected} {ui.risk_badge(risk['level'])}", unsafe_allow_html=True)
        st.metric("Risk Score", f"{risk['total_score']:.0f} / 100")
        st.markdown('<p class="section-title">Why Flagged</p>', unsafe_allow_html=True)
        for r in risk["reasons"]:
            st.markdown(f'<div class="reason-chip">{r}</div>', unsafe_allow_html=True)

        st.code(risk_engine.explain_text(risk, selected), language=None)

        if st.button(":material/auto_awesome: Generate AI-elaborated explanation"):
            context = {
                "account_id": selected, "risk_score": risk["total_score"], "risk_level": risk["level"],
                "reasons": "; ".join(risk["reasons"]),
                "components": risk["components"],
            }
            with st.spinner("Generating explanation..."):
                explanation = get_gemini_response(
                    [], "In plain, professional compliance language, explain in 3-5 sentences why this account "
                        "was flagged and what an investigator should look at first. Use only the data given.",
                    context=context,
                )
            st.markdown(f'<div class="aml-card">{explanation}</div>', unsafe_allow_html=True)
            st.caption(DISCLAIMER)
