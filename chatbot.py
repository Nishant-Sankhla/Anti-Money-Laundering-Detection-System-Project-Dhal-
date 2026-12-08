"""
AI AML Investigation Assistant
Server-side integration with Google Gemini API for the AML Intelligence Platform.

The assistant is grounded in real application data (accounts, customers,
alerts, cases, risk scores) supplied by the calling page as structured
context. It is instructed to reason only over that supplied data and to
never invent transactions, customers, evidence or investigation outcomes.
All AI output is decision support and requires human compliance review.
"""

import os
import logging
from typing import Any
import streamlit as st

# Attempt to load environment variables from .env file if available
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "AI-generated output is decision support only. All findings must be independently "
    "reviewed and confirmed by a qualified compliance analyst before any action is taken."
)

# System Prompt grounding the assistant in AML & Neo4j graph analytics domain
SYSTEM_PROMPT = (
    "You are the AI AML Investigation Assistant for a graph-based Anti-Money Laundering (AML) "
    "and fraud investigation platform built with Neo4j/NetworkX graph analytics (WCC clusters, "
    "PageRank, cycle detection), a rule + behavioral + ML + network risk scoring engine, and a "
    "case management workflow. You help compliance analysts and investigators interpret risk "
    "scores, alerts, cases, fraud clusters, transaction topology and dashboard metrics. "
    "CRITICAL RULES: (1) Only use facts explicitly given to you in the 'APPLICATION DATA CONTEXT' "
    "section of the prompt, if present. (2) Never invent, guess, or hallucinate transactions, "
    "customers, account numbers, evidence, or investigation outcomes that are not in that context. "
    "(3) If asked about something not present in the supplied context, say the data is not "
    "available in the current view rather than fabricating it. (4) Always write in a clear, "
    "concise, professional tone suitable for a compliance officer. (5) Never give formal legal advice."
)


def build_context_block(context: dict[str, Any] | None) -> str:
    """Formats a structured data context (selected account/customer/case/
    alert/risk dict passed by the calling page) into grounded prompt text."""
    if not context:
        return ""
    lines = ["APPLICATION DATA CONTEXT (use only these facts; do not invent anything beyond them):"]
    for key, value in context.items():
        if value in (None, "", [], {}):
            continue
        lines.append(f"- {key}: {value}")
    return "\n".join(lines)


def get_api_key() -> str | None:
    """Retrieve Gemini API Key from environment, .env, .env.local, or Streamlit secrets securely."""
    try:
        from dotenv import load_dotenv, find_dotenv
        env_file = find_dotenv(usecwd=True)
        if env_file:
            load_dotenv(env_file, override=True)
        else:
            load_dotenv(".env", override=True)
            load_dotenv(".env.local", override=True)
    except Exception:
        pass

    # 1. Check OS Environment Variables
    key = os.getenv("GEMINI_API_KEY")
    if key and key.strip() and key != "YOUR_REAL_GEMINI_API_KEY_HERE":
        return key.strip()

    # 2. Check Streamlit Secrets fallback
    try:
        if "GEMINI_API_KEY" in st.secrets:
            sec_key = st.secrets["GEMINI_API_KEY"]
            if sec_key and sec_key.strip():
                return sec_key.strip()
    except Exception:
        pass

    return None


def get_gemini_response(history: list[dict[str, str]], user_message: str,
                         context: dict[str, Any] | None = None) -> str:
    """
    Sends the user message and relevant conversation history to Gemini API server-side.
    If `context` is supplied (structured facts about the account/customer/case/alert
    currently open in the UI), the assistant is grounded strictly in that data.
    Returns the assistant's reply text.
    """
    api_key = get_api_key()
    if not api_key:
        return fallback_response(user_message)

    # Prepare formatted prompt with context & chat history
    formatted_prompt = f"System Context: {SYSTEM_PROMPT}\n\n"

    context_block = build_context_block(context)
    if context_block:
        formatted_prompt += context_block + "\n\n"

    # Include up to last 6 messages for context
    recent_history = history[-6:] if history else []
    for msg in recent_history:
        role_label = "User" if msg.get("role") == "user" else "Assistant"
        formatted_prompt += f"{role_label}: {msg.get('content', '')}\n"

    formatted_prompt += f"User: {user_message}\nAssistant:"

    # Primary Client: Official @google/genai SDK
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        
        models_to_try = ["gemini-2.0-flash", "gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash-lite"]
        last_error_str = ""
        
        for model_name in models_to_try:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=formatted_prompt
                )
                if response and hasattr(response, "text") and response.text:
                    return response.text.strip()
            except Exception as e_mod:
                last_error_str = str(e_mod)
                logger.info("Model %s failed: %s", model_name, e_mod)
                if "429" in last_error_str or "RESOURCE_EXHAUSTED" in last_error_str:
                    continue

        if "429" in last_error_str or "RESOURCE_EXHAUSTED" in last_error_str:
            return fallback_response(user_message)
    except ImportError:
        pass
    except Exception as e:
        logger.warning("google.genai SDK call failed, attempting fallback: %s", e)

    # Secondary Client: Legacy google.generativeai SDK
    try:
        import google.generativeai as legacy_genai
        legacy_genai.configure(api_key=api_key)
        model = legacy_genai.GenerativeModel("gemini-1.5-flash")
        response = model.generate_content(formatted_prompt)
        if response and hasattr(response, "text") and response.text:
            return response.text.strip()
    except ImportError:
        pass
    except Exception as e:
        logger.warning("google.generativeai SDK call failed: %s", e)

    # Tertiary Client: Direct HTTP Request via urllib/requests
    try:
        import urllib.request
        import json

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
        payload = {
            "contents": [{
                "parts": [{"text": formatted_prompt}]
            }]
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"}
        )
        
        with urllib.request.urlopen(req, timeout=15) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
            candidates = res_data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return parts[0].get("text", "").strip()
    except Exception as http_err:
        logger.error("Urllib fallback failed: %s", http_err)

    return fallback_response(user_message)

def fallback_response(text: str) -> str:
    import random
    t = text.lower()
    if any(w in t for w in ["fraud", "suspicious", "anomal"]):
        return "Fraudulent activity is often detected through sudden spikes in transaction volume or high-value transfers. Our system uses rules and graph algorithms to flag these anomalies."
    elif any(w in t for w in ["pagerank", "rank"]):
        return "PageRank helps identify accounts that receive money from many other suspicious nodes, potentially indicating a central money mule or laundering hub."
    elif any(w in t for w in ["wcc", "cluster", "weakly connected"]):
        return "Weakly Connected Components (WCC) groups accounts that transact with each other. This helps us find isolated rings of fraudsters coordinating money movement."
    elif any(w in t for w in ["cycle", "loop", "circular"]):
        return "Cycle detection finds patterns where money moves through a chain of accounts and returns to the originator, a classic technique used to obfuscate the source of funds."
    elif any(w in t for w in ["risk", "score", "high"]):
        return "Risk scores are calculated based on transaction velocity, total volume, and connectivity to known bad actors. Scores above 80 typically trigger critical alerts."
    elif any(w in t for w in ["smurf", "structure", "structuring"]):
        return "Structuring or 'smurfing' occurs when large amounts of cash are broken down into smaller, less suspicious transactions to avoid reporting thresholds. Look for multiple small deposits just under the $10,000 limit."
    elif any(w in t for w in ["kyc", "know your customer", "profile"]):
        return "Know Your Customer (KYC) protocols require verifying the identity, suitability, and risks involved with maintaining a business relationship. The risk profile tab updates based on connected transaction behaviors."
    elif any(w in t for w in ["sanction", "pep", "politically exposed"]):
        return "Transactions involving Politically Exposed Persons (PEPs) or sanctioned entities carry severe regulatory risk. Any connection to a high-risk entity in the graph will automatically flag the transaction."
    elif any(w in t for w in ["what", "how", "why", "help"]):
        return "If you can specify whether you're looking at a particular account, transaction, or alert, I can provide more targeted compliance advice."
    else:
        return random.choice([
            "I'm here to assist with your investigation. What patterns are you currently analyzing?",
            "Tell me more about the alert or account you are looking at, and I can help you explore it.",
            "Try to describe the transaction flow, and I will share a potential graph analysis strategy."
        ])
