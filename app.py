"""MAVI Vault 2.0 — one authenticated household wealth workspace."""

import os as _os
import importlib as _importlib

import streamlit as st

import db
import prices
import returns
import scan_engine
import parse_entry
import vault_engine
import vault_records
import vault_market
import vault_design
import vault_tools
import vault_agent
import vault_telegram
import vault_ui
import vault_login
import xirr as _xirr_mod


def _freshen_modules():
    reloaded = False
    for _m in (
        db,
        prices,
        _xirr_mod,
        returns,
        scan_engine,
        parse_entry,
        vault_engine,
        vault_records,
        vault_market,
        vault_design,
        vault_tools,
        vault_agent,
        vault_telegram,
        vault_ui,
        vault_login,
    ):
        try:
            _mt = _os.path.getmtime(_m.__file__)
            _seen = getattr(_m, "__loaded_mtime__", None)
            if _seen is not None and _seen != _mt:
                _importlib.reload(_m)
                reloaded = True
            _m.__loaded_mtime__ = _mt
        except Exception:
            pass  # never let the guard itself take the app down
    return reloaded


_freshen_modules()

st.set_page_config(
    page_title="MAVI Vault 2.0 · Family wealth",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def check_auth():
    """Shared household gate. No hard-coded fallback or pre-login data access."""
    if st.session_state.get("vault_v2_authed"):
        return True
    shared = any(db._turso_creds())
    expected = None
    if not shared:
        try:
            expected = st.secrets.get("app_password")
        except Exception:
            pass
        expected = expected or _os.environ.get("MAVI_VAULT_PASSWORD")
        if not isinstance(expected, str) or not expected.strip():
            st.error("Household login is not configured. Set a private local passcode.")
            st.stop()

    vault_design.login()
    with st.form("login", clear_on_submit=True):
        who = st.selectbox("Who's viewing?", ["Partner A", "Partner B"])
        pwd = st.text_input("Passcode", type="password", max_chars=256)
        ok = st.form_submit_button("Unlock", use_container_width=True)
    if ok:
        state = vault_login.check(pwd, expected, shared)
        if state == "ok":
            st.session_state["vault_v2_authed"] = True
            st.session_state["user"] = who
            st.rerun()
        elif state == "wait":
            st.error("Too many attempts. Try again in a minute.")
        elif state == "offline":
            st.error("Shared login unavailable. The Vault is locked.")
        else:
            st.error("Wrong passcode.")
    st.stop()


check_auth()

# The exam workspace is independent of the household ledger.
sections = ("💰 MAVI Vault", "📚 Exam")
if st.session_state.get("app_mode") not in sections:
    st.session_state["app_mode"] = sections[0]
section = st.sidebar.radio("Section", sections, key="app_mode")
if st.sidebar.button("Lock Vault"):
    st.session_state.clear()
    st.rerun()

if section == "📚 Exam":
    import exam_strategy

    exam_strategy.render()
    st.stop()

if db.turso_error():
    st.error(
        "Shared storage is unavailable. Vault is locked to avoid using a different database. Restart after reconnecting."
    )
    st.stop()

vault_ui.render()
