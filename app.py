"""
Merchant Friction & Retention Triage — Streamlit dashboard.

Run:  streamlit run app.py

Four tabs: Risk Ranking, Root Cause Breakdown, What-If Simulator,
Invest vs. Offboard + Peer Benchmark. Data source: bundled sample DB
(auto-seeds itself on first run) or CSV upload (validated before running).

How Streamlit works, in one sentence: this script re-runs top to bottom
every time the user touches a widget, and whatever you call (st.metric,
st.plotly_chart, ...) is drawn to the page in order.
"""

import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import models
import warehouse_connector

DB_PATH = Path(__file__).parent / "data" / "triage.db"

# One color language for the whole app: red = High, amber = Medium, green = Low.
TIER_COLORS = {"High": "#D63031", "Medium": "#F39C12", "Low": "#27AE60"}

st.set_page_config(
    page_title="Merchant Friction Triage",
    page_icon="🚨",
    layout="wide",
)

st.title("🚨 Merchant Friction & Retention Triage")
st.caption(
    "Flags merchants showing signs of frustration **before** it becomes churn, "
    "and helps decide what to fix first. Portfolio demonstration project."
)

# ---------------------------------------------------------------- data source
st.sidebar.header("Data source")
source = st.sidebar.radio(
    "Choose input", ["Sample data", "Upload CSVs", "Connect warehouse"])


@st.cache_data  # re-loading the DB on every widget click would be wasteful
def load_sample() -> tuple[pd.DataFrame, pd.DataFrame]:
    conn = sqlite3.connect(DB_PATH)
    merchants = pd.read_sql("SELECT * FROM merchants", conn)
    issues = pd.read_sql("SELECT * FROM issues", conn)
    conn.close()
    return merchants, issues


if source == "Sample data":
    if not DB_PATH.exists():
        # Self-seed on first run (e.g. fresh clone or Streamlit Cloud deploy)
        import seed_data
        seed_data.main()
    merchants, issues = load_sample()
elif source == "Upload CSVs":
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

else:  # Connect warehouse — bring your own Snowflake credentials
    st.sidebar.caption(
        "🔒 Credentials are used only for this session to run the queries — "
        "never stored, logged, or written to disk."
    )
    with st.sidebar.form("warehouse_form"):
        account = st.text_input("Account", placeholder="abc-xy12345")
        user = st.text_input("User")
        password = st.text_input("Password", type="password")
        warehouse = st.text_input("Warehouse")
        database = st.text_input("Database")
        schema = st.text_input("Schema")
        submitted = st.form_submit_button("Connect & fetch")

    if submitted:
        try:
            with st.spinner("Connecting to Snowflake..."):
                wh_merchants, wh_issues = warehouse_connector.fetch_merchants_and_issues({
                    "account": account, "user": user, "password": password,
                    "warehouse": warehouse, "database": database, "schema": schema,
                })
            # Keep the DATA for the session; the credentials are gone after this block
            st.session_state["warehouse_data"] = (wh_merchants, wh_issues)
        except Exception as e:
            st.error(f"Connection failed: {e}")
            st.stop()

    if "warehouse_data" not in st.session_state:
        st.info("Enter your Snowflake credentials in the sidebar and click "
                "**Connect & fetch**. Your warehouse needs `merchants` and "
                "`issues` tables matching the schema in the README.")
        st.stop()

    merchants, issues = st.session_state["warehouse_data"]
    problems = (models.validate_columns(merchants, models.REQUIRED_MERCHANT_COLS, "warehouse merchants table")
                + models.validate_columns(issues, models.REQUIRED_ISSUE_COLS, "warehouse issues table"))
    if problems:
        for p in problems:
            st.error(p)
        st.stop()

scored = models.compute_friction_scores(merchants, issues)

# ------------------------------------------------------------------ KPI row
k1, k2, k3, k4 = st.columns(4)
k1.metric("Merchants", len(scored))
k2.metric("🔴 High risk (≥70)", int((scored["friction_score"] >= 70).sum()))
k3.metric("Open issues", int(scored["unresolved_count"].sum()))
k4.metric("Avg friction score", f"{scored['friction_score'].mean():.1f}")

st.divider()

# --------------------------------------------------------------------- tabs
tab1, tab2, tab3, tab4 = st.tabs(
    ["📊 Risk Ranking", "🔍 Root Cause", "🔮 What-If Simulator",
     "⚖️ Invest vs. Offboard"]
)

# ---------------------------------------------------------- tab 1: ranking
with tab1:
    st.subheader("Merchants ranked by friction score (0–100)")

    fig = px.bar(
        scored.sort_values("friction_score"),   # smallest at bottom
        x="friction_score", y="name",
        orientation="h",
        color="risk_tier",
        color_discrete_map=TIER_COLORS,
        text="friction_score",
        hover_data=["category", "city", "issue_count",
                    "unresolved_count", "order_trend_pct"],
        labels={"friction_score": "Friction score", "name": "",
                "risk_tier": "Risk tier"},
    )
    fig.add_vline(x=70, line_dash="dash", line_color="#D63031",
                  annotation_text="High risk")
    fig.update_layout(height=480, margin=dict(l=0, r=0, t=10, b=0),
                      legend_title_text="")
    st.plotly_chart(fig, width="stretch")

    show = scored[["merchant_id", "name", "category", "city", "friction_score",
                   "risk_tier", "issue_count", "unresolved_count",
                   "order_trend_pct", "monthly_orders"]]
    st.dataframe(
        show, width="stretch", hide_index=True,
        column_config={
            "friction_score": st.column_config.ProgressColumn(
                "Friction score", min_value=0, max_value=100, format="%.1f"),
            "order_trend_pct": st.column_config.NumberColumn(
                "Order trend", format="%.1f%%"),
        },
    )

# ------------------------------------------------------- tab 2: root cause
with tab2:
    st.subheader("Which issue type drives the most friction?")
    breakdown = models.issue_type_breakdown(issues)
    if breakdown.empty:
        st.info("No issues in the dataset.")
    else:
        c1, c2 = st.columns([3, 2])
        with c1:
            fig = px.bar(
                breakdown, x="issue_type", y="friction_contribution",
                color="pct_of_total", color_continuous_scale="Reds",
                text="pct_of_total",
                labels={"issue_type": "", "friction_contribution": "Friction contribution",
                        "pct_of_total": "% of total"},
            )
            fig.update_traces(texttemplate="%{text}%", textposition="outside")
            fig.update_layout(height=420, coloraxis_showscale=False,
                              margin=dict(l=0, r=0, t=20, b=0))
            st.plotly_chart(fig, width="stretch")
        with c2:
            st.dataframe(breakdown, width="stretch", hide_index=True)

        top = breakdown.iloc[0]
        st.success(
            f"**{top['issue_type']}** is the biggest driver "
            f"({top['pct_of_total']}% of total friction, "
            f"{int(top['unresolved_count'])} still unresolved). "
            f"Root-causing this issue type gives the best return."
        )

# -------------------------------------------------------- tab 3: simulator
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

        # Per-merchant before/after — shows WHO benefits, not just the average
        after = models.compute_friction_scores(
            merchants, issues[issues["issue_type"] != pick])
        compare = scored[["name", "friction_score"]].merge(
            after[["merchant_id", "name", "friction_score"]],
            on="name", suffixes=(" (before)", " (after)"))
        fig = go.Figure()
        fig.add_bar(name="Before", y=compare["name"],
                    x=compare["friction_score (before)"],
                    orientation="h", marker_color="#B2BEC3")
        fig.add_bar(name=f"After fixing {pick}", y=compare["name"],
                    x=compare["friction_score (after)"],
                    orientation="h", marker_color="#EB1700")
        fig.update_layout(barmode="group", height=480,
                          margin=dict(l=0, r=0, t=10, b=0),
                          yaxis=dict(autorange="reversed"))
        st.plotly_chart(fig, width="stretch")

        if result["top_beneficiaries"]:
            st.markdown("**Biggest beneficiaries:**")
            st.dataframe(pd.DataFrame(result["top_beneficiaries"]),
                         width="stretch", hide_index=True)

# ------------------------------------- tab 4: invest vs offboard + benchmark
with tab4:
    st.subheader("Triage call for a specific merchant")
    pick = st.selectbox(
        "Merchant", scored["merchant_id"] + " — " + scored["name"])
    mid = pick.split(" — ")[0]
    row = scored[scored["merchant_id"] == mid].iloc[0]

    rec = models.retain_or_invest_recommendation(row)
    # Match the message style to the verdict: error=red, warning=amber, success varies
    if rec["recommendation"] == "Consider offboarding conversation":
        st.error(f"### 🔴 {rec['recommendation']}\n{rec['rationale']}")
    elif rec["recommendation"] == "Invest & fix":
        st.success(f"### 🟢 {rec['recommendation']}\n{rec['rationale']}")
    else:
        st.warning(f"### 🟡 {rec['recommendation']}\n{rec['rationale']}")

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

        gaps = (pd.DataFrame(bench["gaps_by_issue_type"]).T
                  .reset_index(names="issue_type"))
        fig = go.Figure()
        fig.add_bar(name=bench["target_name"], x=gaps["issue_type"],
                    y=gaps["target_rate"], marker_color="#EB1700")
        fig.add_bar(name=f"Healthy {bench['category']} peers",
                    x=gaps["issue_type"], y=gaps["peer_rate"],
                    marker_color="#27AE60")
        fig.update_layout(barmode="group", height=380,
                          yaxis_title="Issues per month",
                          margin=dict(l=0, r=0, t=10, b=0))
        st.plotly_chart(fig, width="stretch")

        if bench["biggest_gap_type"]:
            g = bench["gaps_by_issue_type"][bench["biggest_gap_type"]]
            st.info(f"**Biggest gap: {bench['biggest_gap_type']}** — "
                    f"{g['target_rate']}/mo vs {g['peer_rate']}/mo for peers. "
                    f"Fix this first.")
