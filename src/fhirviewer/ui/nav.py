from __future__ import annotations

import streamlit as st


def goto(**params: object) -> None:
    st.query_params.clear()
    for key, value in params.items():
        st.query_params[key] = str(value)
    st.rerun()


def goto_view(view: str) -> None:
    """Open a view whose query-param name is not a Python identifier, e.g. import."""
    st.query_params.clear()
    st.query_params[view] = "1"
    st.rerun()


def clear_params() -> None:
    st.query_params.clear()
    st.rerun()
