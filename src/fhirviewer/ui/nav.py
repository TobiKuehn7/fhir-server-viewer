from __future__ import annotations

import streamlit as st


def goto(**params: object) -> None:
    st.query_params.clear()
    for key, value in params.items():
        st.query_params[key] = str(value)
    st.rerun()


def clear_params() -> None:
    st.query_params.clear()
    st.rerun()
