"""Administration — Users & Roles. Create users, assign roles, activate /
deactivate accounts, reset passwords, and review last login / activity."""

import pandas as pd
import streamlit as st

from core import ui, auth, db

ui.guard("manage_users", "Users & Roles")
ui.page_header("Users & Roles", "Manage platform accounts and role-based access control.")

user = auth.current_user()

with st.expander(":material/person_add: Create New User"):
    with st.form("create_user_form"):
        c1, c2 = st.columns(2)
        with c1:
            full_name = st.text_input("Full name")
            username = st.text_input("Username")
            email = st.text_input("Email")
        with c2:
            role = st.selectbox("Role", auth.ALL_ROLES, format_func=lambda r: auth.ROLE_LABELS.get(r, r))
            password = st.text_input("Temporary password (min. 8 chars)", type="password")
        submitted = st.form_submit_button("Create User", type="primary")
    if submitted:
        ok, msg = auth.create_user(username, password, role, full_name, email, actor=user["username"])
        if ok:
            st.success(msg)
            st.rerun()
        else:
            st.error(msg)

st.markdown('<p class="section-title">All Users</p>', unsafe_allow_html=True)
users = auth.list_users()
udf = pd.DataFrame([dict(u) for u in users])
udf_display = udf[["user_code", "username", "full_name", "role", "status", "last_login", "failed_attempts"]].copy()
udf_display["role"] = udf_display["role"].map(lambda r: auth.ROLE_LABELS.get(r, r))
st.dataframe(udf_display, use_container_width=True, hide_index=True)

st.markdown('<p class="section-title">Manage a User</p>', unsafe_allow_html=True)
usernames = udf["username"].tolist()
target = st.selectbox("Select user", usernames)
target_row = auth.get_user(target)

m1, m2, m3, m4 = st.columns(4)
with m1:
    new_role = st.selectbox("Role", auth.ALL_ROLES, index=auth.ALL_ROLES.index(target_row["role"]),
                            format_func=lambda r: auth.ROLE_LABELS.get(r, r), key="role_select")
    if st.button("Update Role", use_container_width=True):
        auth.set_user_role(target, new_role, user["username"])
        st.success(f"{target} role updated to {auth.ROLE_LABELS.get(new_role, new_role)}.")
        st.rerun()
with m2:
    if target_row["status"] == "ACTIVE":
        if st.button(":material/block: Deactivate", use_container_width=True, disabled=(target == user["username"])):
            auth.set_user_status(target, "DISABLED", user["username"])
            st.rerun()
    else:
        if st.button(":material/check_circle: Activate", use_container_width=True):
            auth.set_user_status(target, "ACTIVE", user["username"])
            st.rerun()
with m3:
    new_pw = st.text_input("New password", type="password", key="reset_pw")
with m4:
    if st.button(":material/lock_reset: Reset Password", use_container_width=True):
        ok, msg = auth.reset_password(target, new_pw, user["username"])
        st.success(msg) if ok else st.error(msg)

st.caption(f"Last login: {ui.fmt_dt(target_row['last_login']) if target_row['last_login'] else 'Never'} · "
          f"Failed attempts: {target_row['failed_attempts']} · "
          f"{'🔒 Locked until ' + target_row['locked_until'] if target_row['locked_until'] else ''}")
