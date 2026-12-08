"""
Authentication, session management and role-based access control (RBAC).

Passwords are hashed with Argon2id (argon2-cffi) - never stored in plain
text, never hashed with a single unsalted SHA-256 round. Legacy accounts
created by the old SHA-256 scheme (users.json) are transparently upgraded
to Argon2 the next time they log in successfully.
"""

import hashlib
import streamlit as st
from datetime import datetime, timedelta
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

from core import db
from core.audit import log_action

_ph = PasswordHasher()

SESSION_TIMEOUT_MINUTES = 30
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15

# ---------------------------------------------------------------------------
# Roles & permissions
# ---------------------------------------------------------------------------

ROLE_ADMIN = "ADMIN"
ROLE_MANAGER = "AML_MANAGER"
ROLE_ANALYST = "AML_ANALYST"
ROLE_INVESTIGATOR = "INVESTIGATOR"
ROLE_VIEWER = "VIEWER"

ALL_ROLES = [ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR, ROLE_VIEWER]

ROLE_LABELS = {
    ROLE_ADMIN: "Administrator",
    ROLE_MANAGER: "AML Manager",
    ROLE_ANALYST: "AML Analyst",
    ROLE_INVESTIGATOR: "Investigator",
    ROLE_VIEWER: "Viewer / Auditor",
}

_PERM_ROLES = {
    "view_dashboard": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR, ROLE_VIEWER},
    "view_analytics": {ROLE_ADMIN, ROLE_MANAGER, ROLE_VIEWER},
    "investigate": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR, ROLE_VIEWER},
    "view_alerts": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR, ROLE_VIEWER},
    "assign_case": {ROLE_ADMIN, ROLE_MANAGER},
    "create_case": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST},
    "update_case_status": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR},
    "escalate_case": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST},
    "close_case": {ROLE_ADMIN, ROLE_MANAGER},
    "reopen_case": {ROLE_ADMIN, ROLE_MANAGER},
    "final_decision": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR},
    "add_note": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR},
    "upload_evidence": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_INVESTIGATOR},
    "manage_rules": {ROLE_ADMIN, ROLE_MANAGER},
    "manage_users": {ROLE_ADMIN},
    "view_audit_log": {ROLE_ADMIN, ROLE_MANAGER, ROLE_VIEWER},
    "manage_system": {ROLE_ADMIN},
    "import_data": {ROLE_ADMIN, ROLE_MANAGER},
    "run_cypher_queries": {ROLE_ADMIN, ROLE_MANAGER},
    "generate_report": {ROLE_ADMIN, ROLE_MANAGER, ROLE_ANALYST, ROLE_VIEWER},
}


def has_permission(role: str, perm: str) -> bool:
    if role == ROLE_ADMIN:
        return True
    return role in _PERM_ROLES.get(perm, set())


def current_user() -> dict | None:
    return st.session_state.get("user")


def current_role() -> str | None:
    u = current_user()
    return u["role"] if u else None


def require_permission(perm: str) -> bool:
    """Renders an error and returns False if the current user lacks perm."""
    role = current_role()
    if not role or not has_permission(role, perm):
        st.error(":material/block: You do not have permission to perform this action.")
        return False
    return True


# ---------------------------------------------------------------------------
# Password hashing
# ---------------------------------------------------------------------------

def _legacy_sha256(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def _verify(user_row, password: str) -> bool:
    algo = user_row["hash_algo"] or "argon2"
    if algo == "argon2":
        try:
            _ph.verify(user_row["password_hash"], password)
            return True
        except (VerifyMismatchError, InvalidHashError):
            return False
    else:
        # Legacy single-round SHA-256 accounts (pre-upgrade users.json import).
        return user_row["password_hash"] == _legacy_sha256(password)


# ---------------------------------------------------------------------------
# User CRUD
# ---------------------------------------------------------------------------

def list_users() -> list:
    return db.query("SELECT * FROM users ORDER BY created_at DESC")


def get_user(username: str):
    return db.query_one("SELECT * FROM users WHERE username = ?", (username,))


def _next_user_code() -> str:
    row = db.query_one("SELECT COUNT(*) AS c FROM users")
    return f"USR-{1000 + (row['c'] if row else 0) + 1}"


def create_user(username: str, password: str, role: str, full_name: str = "", email: str = "", actor: str = "system") -> tuple[bool, str]:
    username = (username or "").strip().lower()
    if not username:
        return False, "Username is required."
    if len(password) < 8:
        return False, "Password must be at least 8 characters."
    if role not in ALL_ROLES:
        return False, "Invalid role."
    if get_user(username):
        return False, "A user with this username already exists."

    db.execute(
        """INSERT INTO users (user_code, username, email, password_hash, hash_algo, full_name, role, status, created_at, failed_attempts)
           VALUES (?, ?, ?, ?, 'argon2', ?, ?, 'ACTIVE', ?, 0)""",
        (_next_user_code(), username, email, hash_password(password), full_name or username.title(), role, db.now_iso()),
    )
    log_action(actor, "USER_CREATED", "user", username, None, role)
    return True, "User created successfully."


def set_user_status(username: str, status: str, actor: str) -> None:
    prev = get_user(username)
    db.execute("UPDATE users SET status = ? WHERE username = ?", (status, username))
    log_action(actor, "USER_STATUS_CHANGED", "user", username, prev["status"] if prev else None, status)


def set_user_role(username: str, role: str, actor: str) -> None:
    prev = get_user(username)
    db.execute("UPDATE users SET role = ? WHERE username = ?", (role, username))
    log_action(actor, "USER_ROLE_CHANGED", "user", username, prev["role"] if prev else None, role)


def reset_password(username: str, new_password: str, actor: str) -> tuple[bool, str]:
    if len(new_password) < 8:
        return False, "Password must be at least 8 characters."
    db.execute(
        "UPDATE users SET password_hash = ?, hash_algo = 'argon2', failed_attempts = 0, locked_until = NULL WHERE username = ?",
        (hash_password(new_password), username),
    )
    log_action(actor, "PASSWORD_RESET", "user", username, None, None)
    return True, "Password reset."


def change_own_password(username: str, old_password: str, new_password: str) -> tuple[bool, str]:
    user = get_user(username)
    if not user or not _verify(user, old_password):
        return False, "Current password is incorrect."
    if len(new_password) < 8:
        return False, "New password must be at least 8 characters."
    return reset_password(username, new_password, username)


# ---------------------------------------------------------------------------
# Login / logout / session
# ---------------------------------------------------------------------------

def register_self_service(username: str, password: str, full_name: str = "", email: str = "") -> tuple[bool, str]:
    """Public sign-up: always lands in the lowest-privilege VIEWER role."""
    return create_user(username, password, ROLE_VIEWER, full_name, email, actor="self-registration")


def authenticate(username: str, password: str) -> tuple[bool, str]:
    username = (username or "").strip().lower()
    user = get_user(username)
    if not user:
        return False, "Invalid username or password."

    if user["status"] != "ACTIVE":
        return False, "This account has been deactivated. Contact an administrator."

    if user["locked_until"]:
        locked_until = datetime.fromisoformat(user["locked_until"])
        if datetime.now() < locked_until:
            mins = int((locked_until - datetime.now()).total_seconds() // 60) + 1
            return False, f"Account locked due to repeated failed logins. Try again in {mins} min."

    if not _verify(user, password):
        attempts = user["failed_attempts"] + 1
        locked_until = None
        if attempts >= MAX_FAILED_ATTEMPTS:
            locked_until = (datetime.now() + timedelta(minutes=LOCKOUT_MINUTES)).isoformat(timespec="seconds")
            attempts = 0
        db.execute(
            "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE username = ?",
            (attempts, locked_until, username),
        )
        log_action(username, "LOGIN_FAILED", "user", username, None, None)
        if locked_until:
            return False, f"Too many failed attempts. Account locked for {LOCKOUT_MINUTES} minutes."
        return False, "Invalid username or password."

    # Success: transparently upgrade legacy SHA-256 hashes to Argon2.
    if user["hash_algo"] != "argon2":
        db.execute(
            "UPDATE users SET password_hash = ?, hash_algo = 'argon2' WHERE username = ?",
            (hash_password(password), username),
        )

    db.execute(
        "UPDATE users SET last_login = ?, failed_attempts = 0, locked_until = NULL WHERE username = ?",
        (db.now_iso(), username),
    )
    log_action(username, "LOGIN_SUCCESS", "user", username, None, None)
    return True, "Login successful."


def login_session(username: str) -> None:
    user = get_user(username)
    st.session_state.user = dict(user) if user else None
    st.session_state.last_activity = datetime.now().isoformat(timespec="seconds")


def logout_session() -> None:
    user = current_user()
    if user:
        log_action(user["username"], "LOGOUT", "user", user["username"], None, None)
    for key in ("user", "last_activity"):
        st.session_state.pop(key, None)


def is_authenticated() -> bool:
    if "user" not in st.session_state or not st.session_state.user:
        return False
    last = st.session_state.get("last_activity")
    if last:
        elapsed = datetime.now() - datetime.fromisoformat(last)
        if elapsed > timedelta(minutes=SESSION_TIMEOUT_MINUTES):
            logout_session()
            return False
    st.session_state.last_activity = datetime.now().isoformat(timespec="seconds")
    return True


def seed_default_users() -> None:
    """Creates one demo account per role on first run, clearly documented as demo credentials."""
    if db.get_meta("users_seeded"):
        return
    demo_accounts = [
        ("admin", "Admin@12345", ROLE_ADMIN, "Platform Administrator"),
        ("manager", "Manager@12345", ROLE_MANAGER, "AML Manager"),
        ("analyst", "Analyst@12345", ROLE_ANALYST, "AML Analyst"),
        ("investigator", "Investigator@12345", ROLE_INVESTIGATOR, "Case Investigator"),
        ("viewer", "Viewer@12345", ROLE_VIEWER, "Compliance Auditor"),
    ]
    for username, password, role, full_name in demo_accounts:
        if not get_user(username):
            create_user(username, password, role, full_name, f"{username}@aml-demo.local", actor="system-seed")
    db.set_meta("users_seeded", "1")


def migrate_legacy_users_json(path: str = "users.json") -> None:
    """One-time import of the old JSON-file users (SHA-256 hashes). They are
    upgraded to Argon2 automatically the first time they log in again."""
    import json
    import os

    if db.get_meta("legacy_users_migrated") or not os.path.exists(path):
        db.set_meta("legacy_users_migrated", "1")
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            legacy = json.load(f)
    except Exception:
        legacy = {}

    for username, rec in (legacy or {}).items():
        username_norm = username.strip().lower()
        if get_user(username_norm) or not isinstance(rec, dict) or "password_hash" not in rec:
            continue
        db.execute(
            """INSERT OR IGNORE INTO users (user_code, username, email, password_hash, hash_algo, full_name, role, status, created_at, failed_attempts)
               VALUES (?, ?, '', ?, 'sha256', ?, ?, 'ACTIVE', ?, 0)""",
            (_next_user_code(), username_norm, rec["password_hash"], username.title(), ROLE_VIEWER, db.now_iso()),
        )
    db.set_meta("legacy_users_migrated", "1")
