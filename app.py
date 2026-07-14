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

# ------------------------------------------------- custom look & feel (CSS)
st.markdown("""
<style>
/* KPI metrics as cards */
[data-testid="stMetric"] {
    background: #FFFFFF;
    border: 1px solid #EFECEA;
    border-left: 5px solid #EB1700;
    border-radius: 14px;
    padding: 14px 18px;
    box-shadow: 0 2px 10px rgba(25, 25, 25, 0.06);
}
/* Bolder tab labels */
[data-testid="stTabs"] button p { font-weight: 600; }
/* Hero banner */
.hero {
    background: linear-gradient(120deg, #EB1700 0%, #C21300 55%, #8F0E00 100%);
    color: #FFFFFF;
    padding: 26px 30px;
    border-radius: 16px;
    margin-bottom: 14px;
}
.hero h1 { color: #FFFFFF; margin: 0; font-size: 1.9rem; }
.hero p  { color: #FFD9D2; margin: 6px 0 0 0; font-size: 0.95rem; }
</style>
<div class="hero">
  <h1>🚨 Merchant Friction &amp; Retention Triage</h1>
  <p>Spot merchant frustration before it becomes churn — and know what to fix
  first, in dollars. Portfolio demonstration project.</p>
</div>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------- data source
st.sidebar.header("Data source")
source = st.sidebar.radio(
    "Choose input", ["Sample data", "Upload CSVs", "Connect warehouse"])


EMPTY_REVIEWS = pd.DataFrame(columns=models.REQUIRED_REVIEW_COLS)


@st.cache_data  # re-loading the DB on every widget click would be wasteful
def load_sample() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    conn = sqlite3.connect(DB_PATH)
    merchants = pd.read_sql("SELECT * FROM merchants", conn)
    issues = pd.read_sql("SELECT * FROM issues", conn)
    try:
        reviews = pd.read_sql("SELECT * FROM reviews", conn)
    except Exception:  # older DB seeded before the reviews table existed
        reviews = EMPTY_REVIEWS
    conn.close()
    return merchants, issues, reviews


if source == "Sample data":
    if not DB_PATH.exists():
        # Self-seed on first run (e.g. fresh clone or Streamlit Cloud deploy)
        import seed_data
        seed_data.main()
    merchants, issues, reviews = load_sample()
    if reviews.empty:
        st.sidebar.warning("Your sample DB predates reviews — run "
                           "`python seed_data.py` to refresh it.")
elif source == "Upload CSVs":
    st.sidebar.markdown(
        "**merchants.csv** needs: `" + ", ".join(models.REQUIRED_MERCHANT_COLS) + "`\n\n"
        "**issues.csv** needs: `" + ", ".join(models.REQUIRED_ISSUE_COLS) + "`"
    )
    m_file = st.sidebar.file_uploader("merchants.csv", type="csv")
    i_file = st.sidebar.file_uploader("issues.csv", type="csv")
    r_file = st.sidebar.file_uploader("reviews.csv (optional)", type="csv")
    if not (m_file and i_file):
        st.info("Upload both merchants.csv and issues.csv in the sidebar to begin.")
        st.stop()
    merchants = pd.read_csv(m_file)
    issues = pd.read_csv(i_file)
    reviews = pd.read_csv(r_file) if r_file else EMPTY_REVIEWS
    problems = (models.validate_columns(merchants, models.REQUIRED_MERCHANT_COLS, "merchants.csv")
                + models.validate_columns(issues, models.REQUIRED_ISSUE_COLS, "issues.csv"))
    if r_file:
        problems += models.validate_columns(reviews, models.REQUIRED_REVIEW_COLS, "reviews.csv")
    if problems:
        for p in problems:
            st.error(p)
        st.stop()

else:  # Connect warehouse — bring your own database, any engine
    st.sidebar.caption(
        "🔒 Credentials are used only for this session to run the queries — "
        "never stored, logged, or written to disk."
    )
    db_type = st.sidebar.selectbox(
        "Warehouse type",
        ["PostgreSQL", "MySQL", "Snowflake", "Redshift", "Other (SQLAlchemy URL)"],
    )

    with st.sidebar.form("warehouse_form"):
        if db_type == "Other (SQLAlchemy URL)":
            st.caption("Any SQLAlchemy URL works, e.g. "
                       "`sqlite:///data/triage.db` or "
                       "`postgresql+psycopg2://user:pass@host:5432/db`")
            raw_url = st.text_input("Connection URL", type="password")
        elif db_type == "Snowflake":
            account = st.text_input("Account", placeholder="abc-xy12345")
            user = st.text_input("User")
            password = st.text_input("Password", type="password")
            warehouse = st.text_input("Warehouse")
            database = st.text_input("Database")
            schema = st.text_input("Schema")
        else:  # PostgreSQL / MySQL / Redshift share the same shape
            host = st.text_input("Host", placeholder="db.mycompany.com")
            port = st.text_input(
                "Port", placeholder=str(warehouse_connector.DEFAULT_PORTS[db_type]))
            database = st.text_input("Database")
            user = st.text_input("User")
            password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Connect & fetch")

    if submitted:
        try:
            if db_type == "Other (SQLAlchemy URL)":
                url = raw_url
            elif db_type == "Snowflake":
                url = warehouse_connector.build_url(
                    db_type, user=user, password=password, account=account,
                    database=database, schema=schema, warehouse=warehouse)
            else:
                url = warehouse_connector.build_url(
                    db_type, user=user, password=password, host=host,
                    port=port, database=database)
            with st.spinner(f"Connecting to {db_type}..."):
                wh_merchants, wh_issues = warehouse_connector.fetch_merchants_and_issues(url)
            # Keep the DATA for the session; the credentials/URL are gone after this block
            st.session_state["warehouse_data"] = (wh_merchants, wh_issues)
        except Exception as e:
            st.error(f"Connection failed: {e}")
            st.stop()

    if "warehouse_data" not in st.session_state:
        st.info("Pick your warehouse type in the sidebar, enter credentials, and "
                "click **Connect & fetch**. Your warehouse needs `merchants` and "
                "`issues` tables matching the schema in the README.")
        st.stop()

    merchants, issues = st.session_state["warehouse_data"]
    reviews = EMPTY_REVIEWS  # reviews table optional for warehouse sources
    problems = (models.validate_columns(merchants, models.REQUIRED_MERCHANT_COLS, "warehouse merchants table")
                + models.validate_columns(issues, models.REQUIRED_ISSUE_COLS, "warehouse issues table"))
    if problems:
        for p in problems:
            st.error(p)
        st.stop()

scored = models.compute_friction_scores(merchants, issues)

# ------------------------------------------------------------------ KPI row
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Merchants", len(scored))
k2.metric("🔴 High risk (≥70)", int((scored["friction_score"] >= 70).sum()))
k3.metric("Open issues", int(scored["unresolved_count"].sum()))
k4.metric("Avg friction score", f"{scored['friction_score'].mean():.1f}")
k5.metric("💸 Revenue at risk /mo", f"${scored['revenue_at_risk_monthly'].sum():,.0f}")

st.divider()

# --------------------------------------------------------------------- tabs
tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["📊 Risk Ranking", "🔍 Root Cause", "🔮 What-If Simulator",
     "⚖️ Invest vs. Offboard", "💬 Customer Voice"]
)

# ---------------------------------------------------------- tab 1: ranking
with tab1:
    st.subheader("Merchants ranked by friction score (0–100)")
    view = st.radio("View", ["🏆 Ranking", "💸 Revenue-at-risk map"],
                    horizontal=True, label_visibility="collapsed")

    if view == "💸 Revenue-at-risk map":
        # Treemap: box AREA = dollars at risk, COLOR = friction score.
        # Big dark boxes = the expensive problems.
        fig = px.treemap(
            scored, path=["category", "name"], values="revenue_at_risk_monthly",
            color="friction_score", color_continuous_scale="Reds",
            range_color=[0, 100],
            hover_data=["risk_tier", "monthly_orders"],
        )
        fig.update_layout(height=480, margin=dict(l=0, r=0, t=10, b=0),
                          coloraxis_colorbar_title="Friction")
        st.plotly_chart(fig, width="stretch")
        st.caption("Box size = monthly revenue at risk. Color = friction score. "
                   "Big and dark = fix first.")
    else:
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
                   "order_trend_pct", "monthly_orders", "revenue_at_risk_monthly"]]
    st.dataframe(
        show, width="stretch", hide_index=True,
        column_config={
            "friction_score": st.column_config.ProgressColumn(
                "Friction score", min_value=0, max_value=100, format="%.1f"),
            "order_trend_pct": st.column_config.NumberColumn(
                "Order trend", format="%.1f%%"),
            "revenue_at_risk_monthly": st.column_config.NumberColumn(
                "Revenue at risk /mo", format="$%.0f"),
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

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Avg score before", result["avg_score_before"])
        c2.metric("Avg score after", result["avg_score_after"],
                  delta=-result["avg_improvement"], delta_color="inverse")
        c3.metric("Merchants affected", result["merchants_affected"])
        c4.metric("💸 Revenue protected /yr",
                  f"${result['revenue_protected_annual']:,.0f}")

        if result["revenue_protected_monthly"] > 0:
            st.success(
                f"Eliminating **{pick}** would move "
                f"${result['revenue_protected_monthly']:,.0f}/mo "
                f"(${result['revenue_protected_annual']:,.0f}/yr) of merchant "
                f"revenue out of the at-risk column — that's the budget case "
                f"for this fix."
            )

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

    d1, d2, d3 = st.columns(3)
    d1.metric("Monthly revenue", f"${row['monthly_revenue']:,.0f}")
    d2.metric("Churn probability", f"{row['churn_probability']:.0%}")
    d3.metric("💸 Revenue at risk /mo", f"${row['revenue_at_risk_monthly']:,.0f}")

    # --- Gauge + friction fingerprint -------------------------------------
    g1, g2 = st.columns([2, 3])
    with g1:
        tier_color = TIER_COLORS.get(row["risk_tier"], "#B2BEC3")
        gauge = go.Figure(go.Indicator(
            mode="gauge+number",
            value=float(row["friction_score"]),
            number={"suffix": " / 100"},
            title={"text": "Friction score"},
            gauge={
                "axis": {"range": [0, 100]},
                "bar": {"color": tier_color, "thickness": 0.35},
                "steps": [
                    {"range": [0, 40], "color": "#E8F8EF"},
                    {"range": [40, 70], "color": "#FDF3E0"},
                    {"range": [70, 100], "color": "#FDEAEA"},
                ],
                "threshold": {"line": {"color": "#D63031", "width": 3},
                              "value": 70},
            },
        ))
        gauge.update_layout(height=280, margin=dict(l=30, r=30, t=40, b=10))
        st.plotly_chart(gauge, width="stretch")

    with g2:
        # Friction fingerprint: the five score components vs healthy peers.
        # Shows WHY the score is high, not just that it is.
        comp_cols = ["comp_frequency", "comp_severity", "comp_unresolved",
                     "comp_resolution", "comp_trend"]
        comp_labels = ["Issue frequency", "Severity", "Open backlog",
                       "Slow resolution", "Order decline"]
        peers_fp = scored[(scored["category"] == row["category"])
                          & (scored["merchant_id"] != mid)
                          & (scored["friction_score"] < 40)]
        if peers_fp.empty:
            peers_fp = scored[scored["merchant_id"] != mid]
        radar = go.Figure()
        radar.add_trace(go.Scatterpolar(
            r=[row[c] for c in comp_cols], theta=comp_labels,
            fill="toself", name=row["name"],
            line_color="#EB1700", fillcolor="rgba(235, 23, 0, 0.25)"))
        radar.add_trace(go.Scatterpolar(
            r=[peers_fp[c].mean() for c in comp_cols], theta=comp_labels,
            fill="toself", name="Healthy peers",
            line_color="#27AE60", fillcolor="rgba(39, 174, 96, 0.15)"))
        radar.update_layout(
            polar=dict(radialaxis=dict(range=[0, 100], showticklabels=False)),
            height=280, margin=dict(l=60, r=60, t=30, b=30),
            legend=dict(orientation="h", yanchor="bottom", y=-0.2),
        )
        st.plotly_chart(radar, width="stretch")
        st.caption("**Friction fingerprint** — each axis is one scoring "
                   "component (0–100). The red shape spiking past the green "
                   "one shows exactly where this merchant hurts.")

    driver = models.merchant_main_driver(issues, mid)
    if driver:
        st.info(
            f"**Main friction driver: {driver['main_issue_type']}** — "
            f"{driver['contribution_pct']:.0f}% of this merchant's friction "
            f"({driver['issue_count']} issues, {driver['unresolved_count']} still open). "
            f"If you fix one thing for {row['name']}, fix this."
        )

    # This merchant's worst recent reviews — the customer side of the story
    mine = reviews[reviews["merchant_id"] == mid]
    if not mine.empty:
        worst = mine.sort_values(["rating", "created_at"]).head(3)
        st.markdown(f"**What {row['name']}'s customers are saying "
                    f"(avg {mine['rating'].mean():.1f}⭐, worst first):**")
        for _, rv in worst.iterrows():
            st.markdown(f"> {'⭐' * int(rv['rating'])} — *\"{rv['review_text']}\"*")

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

# ------------------------------------------------------ tab 5: customer voice
with tab5:
    st.subheader("What customers are saying — and does it match the ops data?")
    if reviews.empty:
        st.info("No reviews in this data source. Sample data includes them; "
                "CSV uploads can add a reviews.csv.")
    else:
        rm = models.review_metrics(reviews)
        merged = scored.merge(rm, on="merchant_id", how="left")

        c1, c2 = st.columns([3, 2])
        with c1:
            # The money chart: operational friction vs customer rating.
            fig = px.scatter(
                merged.dropna(subset=["avg_rating"]),
                x="friction_score", y="avg_rating",
                color="risk_tier", color_discrete_map=TIER_COLORS,
                size="monthly_orders", hover_name="name",
                labels={"friction_score": "Friction score (ops data)",
                        "avg_rating": "Avg customer rating",
                        "risk_tier": "Risk tier"},
            )
            fig.update_layout(height=420, margin=dict(l=0, r=0, t=10, b=0))
            st.plotly_chart(fig, width="stretch")
            st.caption("Each bubble is a merchant (size = order volume). "
                       "High friction + still-decent rating = the early-warning "
                       "window where intervention is cheapest.")
        with c2:
            themes = models.complaint_themes(reviews)
            if themes.empty:
                st.info("No negative reviews to mine for themes.")
            else:
                fig = px.bar(
                    themes, x="mentions", y="theme", orientation="h",
                    text="pct_of_negative_reviews",
                    labels={"mentions": "Mentions in negative reviews", "theme": ""},
                )
                fig.update_traces(marker_color="#EB1700",
                                  texttemplate="%{text}%", textposition="outside")
                fig.update_layout(height=420, margin=dict(l=0, r=0, t=10, b=0),
                                  yaxis=dict(autorange="reversed"))
                st.plotly_chart(fig, width="stretch")

        st.markdown("**Lowest-rated recent reviews across the platform:**")
        worst = reviews.sort_values(["rating", "created_at"]).head(5).merge(
            merchants[["merchant_id", "name"]], on="merchant_id")
        for _, rv in worst.iterrows():
            st.markdown(f"> {'⭐' * int(rv['rating'])} **{rv['name']}** — "
                        f"*\"{rv['review_text']}\"*")
