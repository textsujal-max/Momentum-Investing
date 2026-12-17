"""Momentum Lab v2: entry file for Streamlit (local: `streamlit run app/Home.py`)."""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

st.set_page_config(page_title="Momentum Lab", page_icon="📈", layout="wide")

import ui  # noqa: E402

ui.password_gate()
V = Path(__file__).resolve().parent / "views"
pages = [
    st.Page(str(V / "this_month.py"), title="This month", icon="🗓️", default=True),
    st.Page(str(V / "backtest.py"), title="Backtest", icon="🧪"),
    st.Page(str(V / "compare.py"), title="Compare", icon="⚖️"),
    st.Page(str(V / "data_health.py"), title="Data health", icon="🩺"),
    st.Page(str(V / "how_it_works.py"), title="How it works", icon="📘"),
]
st.navigation(pages).run()
