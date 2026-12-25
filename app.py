"""Crestline Finance Assistant: ask the finance data questions in plain English.

Run locally:  streamlit run app.py
Needs a Google Gemini API key in .streamlit/secrets.toml (GEMINI_API_KEY = "...") or the
GEMINI_API_KEY environment variable. Never put the key in this file or on GitHub.
"""
import os

import pandas as pd
import streamlit as st

import assistant as A

st.set_page_config(page_title="Crestline Finance Assistant", page_icon="📊", layout="wide")


def setting(name, default=None):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:  # noqa: BLE001 - no secrets file locally is fine
        pass
    return os.environ.get(name, default)


API_KEY = setting("GEMINI_API_KEY")
MODEL = setting("GEMINI_MODEL", "gemini-flash-latest")


@st.cache_resource
def get_db():
    return A.build_db()


@st.cache_resource
def get_client():
    from google import genai
    return genai.Client(api_key=API_KEY)


@st.cache_data(show_spinner=False, max_entries=500)
def llm(prompt: str) -> str:
    """Cached: the same question is answered from memory, so it doesn't use the daily AI quota."""
    resp = get_client().models.generate_content(model=MODEL, contents=prompt)
    return resp.text or ""


def show_chart(df: pd.DataFrame, kind: str):
    if kind == "none" or df is None or len(df) < 2:
        return
    text_cols = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    num_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    if not text_cols or not num_cols:
        return
    chart_df = df.set_index(text_cols[0])[num_cols[:2]]
    if kind == "line":
        st.line_chart(chart_df)
    else:
        st.bar_chart(chart_df, stack=False)  # side by side, never stacked


def pretty(df: pd.DataFrame):
    """Commas for big numbers, 2 decimals for small ones (ratios, margins)."""
    fmt = {}
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]):
            fmt[c] = "{:,.0f}" if df[c].abs().max() >= 100 else "{:,.2f}"
    return df.style.format(fmt, na_rep="")


# ---------------------------------------------------------------- page
st.title("📊 Crestline Finance Assistant")
st.caption(
    "Ask the finance data a question in plain English. The AI writes the SQL using agreed business "
    "definitions, the app checks it is read-only, and you see the answer, a chart and the exact query. "
    "**Sample project with fictional data** (Crestline Capital, 5 branches, Jan 2025 to Nov 2026, PKR)."
)

with st.sidebar:
    st.subheader("Try a question")
    samples = [
        "Which branch had the highest net profit in 2026?",
        "How did profit compare with budget by branch this year?",
        "Show monthly loan loss provision by branch",
        "What is our profit margin by quarter?",
        "Which revenue line grew fastest from 2025 to 2026?",
        "Top 3 expense accounts in Multan this year",
    ]
    for s in samples:
        if st.button(s, use_container_width=True):
            st.session_state["q"] = s
    st.divider()
    st.markdown(
        "**How it stays accurate**\n"
        "- A glossary defines revenue, net profit, margin and budget variance\n"
        "- Checked example queries guide the AI\n"
        "- Only read-only SELECT queries can run\n"
        "- Every answer shows its SQL, so it can be checked"
    )
    st.caption(f"Model: {MODEL}")

if not API_KEY:
    st.warning("Add a Gemini API key (GEMINI_API_KEY) in the app's secrets to start asking questions.")
    st.stop()

question = st.text_input(
    "Your question", key="q", placeholder="e.g. Which branch missed its budget most in 2026?"
)

if question:
    with st.spinner("Thinking..."):
        try:
            out = A.ask(question, llm, get_db())
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                st.error("The AI is busy or the free limit for this model is used up. Wait a minute and try again.")
            elif "not found" in msg.lower() or "404" in msg:
                st.error(f"The AI model '{MODEL}' isn't available. Set GEMINI_MODEL in the secrets to a current model name.")
            else:
                st.error(f"Sorry, something went wrong talking to the AI: {msg[:300]}")
            st.stop()

    if out["explanation"]:
        st.info(out["explanation"])
    if out["error"]:
        st.error(f"I couldn't run that query safely: {out['error']} Try rephrasing the question.")
    elif out["df"] is not None:
        df = out["df"]
        if df.empty:
            st.write("No rows matched that question.")
        else:
            left, right = st.columns([3, 2])
            with left:
                show_chart(df, out["chart"])
            with right:
                st.dataframe(pretty(df), use_container_width=True, hide_index=True)
                st.download_button("Download CSV", df.to_csv(index=False), "answer.csv", "text/csv")
    with st.expander("SQL used"):
        st.code(out["sql"] or "-- no query: the question can't be answered from this data", language="sql")
