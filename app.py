"""
Merchant Friction & Retention Triage — Streamlit dashboard.

Run:  streamlit run app.py

Four tabs: Risk Ranking, Root Cause Breakdown, What-If Simulator,
Invest vs. Offboard + Peer Benchmark. Data source: bundled sample DB
(run seed_data.py first) or CSV upload (validated before running).
"""

import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

import models

DB_PATH = Path(__file__).parent / "data" / "triage.db"

st.set_page_config(page_title="Merchant Friction Triage", layout="wide")
st.title("Merchant Friction & Retention Triage")
st.caption(
    "Flags merchants showing signs of frustration before it becomes churn, "
    "and helps decide what to fix first. Portfolio demonstration project."
)

# ---------------------------------------------------------------- data source
st.sidebar.header("Data source")
source = st.sidebar.radio("Choose input", ["Sample data", "Upload CSVs"])


@st.cache_data
def load_sample() -> tuple[pd.DataFrame, pd.DataFrame]:
    conn = sqlite3.connect(DB_PATH)
    merchants = pd.read_sql("SELECT * FROM merchants", conn)
    issues = pd.read_sql("SELECT * FROM issues", conn)
    conn.close()
    return merchants, issues


merchants = issues = None

if source == "Sample data":
    if not DB_PATH.exists():
        # Self-seed on first run (e.g. fresh clone or Streamlit Cloud deploy)
        import seed_data
        seed_data.main()
    merchants, issues = load_sample()
else:
    st.sidebar.markdown(
        "**merchants.csv** needs: `" + ", ".join(models.REQUIRED_MERCHANT_COLS) + "`\n\n"
        "**issues.csv** needs: `" + ", ".join(models.REQUIRED_ISSUE_COLS) + "`"
    )
    m_file = st.sidebar.file_uploader("merchants.csv", type="csv")
    i_file = st.sidebar.file_uploader("issues.csv", type="csv")
    if not (m_file and i_file):
        st.info("Upload both merchants.csv and issues.csv in the sidebar to begin.")
        st.stop()
    merchants = pd.read_csv(m_file)
    issues = pd.read_csv(i_file)
    problems = (models.validate_columns(merchants, models.REQUIRED_MERCHANT_COLS, "merchants.csv")
                + models.validate_columns(issues, models.REQUIRED_ISSUE_COLS, "issues.csv"))
    if problems:
        for p in problems:
            st.error(p)
        st.stop()

scored = models.compute_friction_scores(merchants, issues)

# --------------------------------------------------------------------- tabs
tab1, tab2, tab3, tab4 = st.tabs(
    ["Risk Ranking", "Root Cause Breakdown", "What-If Simulator",
     "Invest vs. Offboard + Peer Benchmark"]
)

with tab1:
    st.subheader("Merchants ranked by friction score (0–100)")
    c1, c2, c3 = st.columns(3)
    c1.metric("High risk (≥70)", int((scored["friction_score"] >= 70).sum()))
    c2.metric("Medium risk (40–69)", int(scored["friction_score"].between(40, 69.9).sum()))
    c3.metric("Average score", f"{scored['friction_score'].mean():.1f}")
    show = scored[["merchant_id", "name", "category", "city", "friction_score",
                   "risk_tier", "issue_count", "unresolved_count",
                   "order_trend_pct", "monthly_orders"]]
    st.dataframe(show, width="stretch", hide_index=True)
    st.bar_chart(scored.set_index("name")["friction_score"])

with tab2:
    st.subheader("Which issue type drives the most friction?")
    breakdown = models.issue_type_breakdown(issues)
    if breakdown.empty:
        st.info("No issues in the dataset.")
    else:
        st.dataframe(breakdown, width="stretch", hide_index=True)
        st.bar_chart(breakdown.set_index("issue_type")["friction_contribution"])
        top = breakdown.iloc[0]
        st.success(
            f"**{top['issue_type']}** is the biggest driver "
            f"({top['pct_of_total']}% of total friction, "
            f"{int(top['unresolved_count'])} still unresolved). "
            f"Root-causing this issue type gives the best return."
        )

with tab3:
    st.subheader("If we fixed one issue type entirely, what happens?")
    types = sorted(issues["issue_type"].unique()) if not issues.empty else []
    if not types:
        st.info("No issues to simulate.")
    else:
        pick = st.selectbox("Issue type to eliminate", types)
        result = models.simulate_fix(merchants, issues, pick)
        c1, c2, c3 = st.columns(3)
        c1.metric("Avg score before", result["avg_score_before"])
        c2.metric("Avg score after", result["avg_score_after"],
                  delta=-result["avg_improvement"], delta_color="inverse")
        c3.metric("Merchants affected", result["merchants_affected"])
        if result["top_beneficiaries"]:
            st.markdown("**Biggest beneficiaries:**")
            st.dataframe(pd.DataFrame(result["top_beneficiaries"]),
                         width="stretch", hide_index=True)

with tab4:
    st.subheader("Triage call for a specific merchant")
    pick = st.selectbox(
        "Merchant", scored["merchant_id"] + " — " + scored["name"])
    mid = pick.split(" — ")[0]
    row = scored[scored["merchant_id"] == mid].iloc[0]

    rec = models.retain_or_invest_recommendation(row)
    color = {"Invest & fix": "🟢", "Monitor": "🟡",
             "Consider offboarding conversation": "🔴"}.get(rec["recommendation"], "")
    st.markdown(f"### {color} {rec['recommendation']}")
    st.write(rec["rationale"])

    st.divider()
    st.subheader("Peer benchmark")
    bench = models.peer_benchmark(merchants, issues, mid)
    if "error" in bench:
        st.warning(bench["error"])
    else:
        st.write(bench["summary"])
        if bench["used_fallback_peers"]:
            st.caption("No fully healthy peers in this category — comparing "
                       "against all same-category merchants instead.")
        gaps = pd.DataFrame(bench["gaps_by_issue_type"]).T.reset_index(
            names="issue_type")
        st.dataframe(gaps, width="stretch", hide_index=True)
