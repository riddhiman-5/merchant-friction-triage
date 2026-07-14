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
import plotly.io as pio
import streamlit as st

import models
import warehouse_connector

# All charts inherit a dark, transparent-background template so they sit on
# the app's dark panels instead of bringing their own white rectangles.
_dark = go.layout.Template(pio.templates["plotly_dark"])
_dark.layout.paper_bgcolor = "rgba(0,0,0,0)"
_dark.layout.plot_bgcolor = "rgba(0,0,0,0)"
_dark.layout.font.family = "Inter, sans-serif"
pio.templates["mp_dark"] = _dark
pio.templates.default = "mp_dark"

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
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

html, body, [class*="st-"], [data-testid="stAppViewContainer"] * {
    font-family: 'Inter', -apple-system, sans-serif;
}
/* ...but NOT the icon font, or icons render as literal text like "arrow_down" */
[data-testid="stIconMaterial"], [data-testid="stExpanderToggleIcon"],
.material-symbols-rounded, [class*="material-symbols"] {
    font-family: 'Material Symbols Rounded' !important;
}
/* Hide Streamlit chrome so it reads as a product, not a script */
#MainMenu, footer { visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 1.0rem; max-width: 1250px; }

/* Dark console background */
[data-testid="stAppViewContainer"] {
    background: radial-gradient(1000px 500px at 80% -10%, #16233C 0%, transparent 60%),
                linear-gradient(180deg, #0A101E 0%, #0B1220 100%);
}

/* Navbar */
.navbar {
    display: flex; align-items: center; justify-content: space-between;
    background: #121A2C; border: 1px solid #223049; border-radius: 16px;
    padding: 12px 20px; margin-bottom: 12px;
}
.brand { display: flex; gap: 12px; align-items: center; }
.logo {
    width: 40px; height: 40px; border-radius: 11px; color: #FFF;
    background: linear-gradient(135deg, #FF4438, #B31200);
    display: flex; align-items: center; justify-content: center;
    font-weight: 800; font-size: 19px;
}
.brand-name { font-size: 1.15rem; font-weight: 800; letter-spacing: -0.02em;
              color: #E7ECF5; line-height: 1.1; }
.brand-sub  { color: #93A0B4; font-size: 0.78rem; }
.navchips { display: flex; gap: 8px; }
.chip {
    background: #0E1626; border: 1px solid #223049; border-radius: 999px;
    padding: 6px 14px; font-size: 0.75rem; font-weight: 600; color: #93A0B4;
}
.chip-live { color: #3DDC84; border-color: #1E4030; }

/* Hero: dark panel with a red glow, like a SaaS console header */
.hero {
    background: radial-gradient(900px 260px at 15% -60%, rgba(255,68,56,0.28), transparent),
                #121A2C;
    border: 1px solid #223049;
    color: #E7ECF5; padding: 24px 28px; border-radius: 16px; margin-bottom: 14px;
}
.hero h1 { color: #FFFFFF; margin: 0; font-size: 1.7rem; font-weight: 800;
           letter-spacing: -0.02em; }
.hero p  { color: #93A0B4; margin: 6px 0 0 0; font-size: 0.92rem; }

/* KPI cards (custom HTML, icon-card style) */
.kpi-row { display: flex; gap: 14px; margin: 4px 0 10px 0; }
.kpi {
    flex: 1; background: #121A2C; border: 1px solid #223049;
    border-radius: 16px; padding: 18px 16px; text-align: center;
}
.kpi-icon {
    width: 46px; height: 46px; border-radius: 50%; margin: 0 auto 10px auto;
    display: flex; align-items: center; justify-content: center; font-size: 20px;
    background: rgba(255,68,56,0.12);
}
.kpi-value { font-size: 1.7rem; font-weight: 800; color: #FFFFFF; line-height: 1.1; }
.kpi-label { font-size: 0.68rem; font-weight: 700; letter-spacing: 0.08em;
             text-transform: uppercase; color: #93A0B4; margin-top: 6px; }

/* Streamlit metrics used inside tabs -> dark panels */
[data-testid="stMetric"] {
    background: #121A2C; border: 1px solid #223049;
    border-left: 5px solid #FF4438; border-radius: 14px;
    padding: 14px 18px;
}

/* Tabs as pills */
[data-testid="stTabs"] [data-baseweb="tab-list"] { gap: 6px; }
[data-testid="stTabs"] [data-baseweb="tab"] {
    background: #121A2C; border: 1px solid #223049;
    border-radius: 999px; padding: 6px 16px;
}
[data-testid="stTabs"] [aria-selected="true"] {
    background: #FF4438 !important; border-color: #FF4438 !important; }
[data-testid="stTabs"] [aria-selected="true"] p { color: #FFFFFF !important; }
[data-testid="stTabs"] [data-baseweb="tab-highlight"],
[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }
[data-testid="stTabs"] button p { font-weight: 600; font-size: 0.86rem; }

/* Sidebar */
[data-testid="stSidebar"] { background: #0E1626; border-right: 1px solid #223049; }

/* Footer */
.appfooter {
    text-align: center; color: #93A0B4; font-size: 0.8rem;
    margin-top: 30px; padding: 16px; border-top: 1px solid #223049;
}
.appfooter a { color: #FF4438; text-decoration: none; font-weight: 600; }
</style>

<div class="navbar">
  <div class="brand">
    <div class="logo">M</div>
    <div>
      <div class="brand-name">MerchantPulse</div>
      <div class="brand-sub">Friction &amp; Retention Triage</div>
    </div>
  </div>
  <div class="navchips">
    <span class="chip chip-live">● Live demo</span>
    <span class="chip">SQL</span>
    <span class="chip">Python</span>
    <span class="chip">Streamlit</span>
    <span class="chip">FastAPI</span>
  </div>
</div>

<div class="hero">
  <h1>Spot merchant frustration before it becomes churn.</h1>
  <p>Friction scoring, root-cause analysis, and invest-vs-offboard calls —
  with every decision priced in dollars. Portfolio demonstration project.</p>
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

# ---------------------------------------------- interactive scoring weights
with st.sidebar.expander("⚖️ Scoring weights — make it YOUR model"):
    st.caption("Drag to re-weight the score components. The whole dashboard "
               "recalculates live. Weights auto-normalize to 100%.")
    user_weights = {
        "frequency": st.slider("Issue frequency", 0, 50,
                               int(models.WEIGHTS["frequency"] * 100)),
        "severity": st.slider("Severity", 0, 50,
                              int(models.WEIGHTS["severity"] * 100)),
        "unresolved": st.slider("Open backlog", 0, 50,
                                int(models.WEIGHTS["unresolved"] * 100)),
        "resolution": st.slider("Slow resolution", 0, 50,
                                int(models.WEIGHTS["resolution"] * 100)),
        "trend": st.slider("Order decline", 0, 50,
                           int(models.WEIGHTS["trend"] * 100)),
    }

scored = models.compute_friction_scores(merchants, issues, user_weights)

# ------------------------------------------------------------------ KPI row
def kpi_card(icon: str, value: str, label: str) -> str:
    return (f'<div class="kpi"><div class="kpi-icon">{icon}</div>'
            f'<div class="kpi-value">{value}</div>'
            f'<div class="kpi-label">{label}</div></div>')


st.markdown(
    '<div class="kpi-row">'
    + kpi_card("🏪", f"{len(scored)}", "Merchants monitored")
    + kpi_card("🚨", f"{int((scored['friction_score'] >= 70).sum())}", "High risk (≥70)")
    + kpi_card("🧾", f"{int(scored['unresolved_count'].sum())}", "Open issues")
    + kpi_card("📊", f"{scored['friction_score'].mean():.1f}", "Avg friction score")
    + kpi_card("💸", f"${scored['revenue_at_risk_monthly'].sum():,.0f}", "Revenue at risk / mo")
    + '</div>',
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------- tabs
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
    ["📊 Risk Ranking", "🔍 Root Cause", "🔮 What-If Simulator",
     "⚖️ Invest vs. Offboard", "💬 Customer Voice", "📋 Action Plan"]
)

# ---------------------------------------------------------- tab 1: ranking
with tab1:
    st.subheader("Merchants ranked by friction score (0–100)")

    # Live search + filters, like any real web app
    f1, f2, f3 = st.columns([2, 1.5, 1.5])
    query = f1.text_input("🔎 Search merchants", placeholder="Type a name...",
                          label_visibility="collapsed")
    cats = f2.multiselect("Category", sorted(scored["category"].unique()),
                          placeholder="All categories")
    tiers = f3.multiselect("Risk tier", ["High", "Medium", "Low"],
                           placeholder="All risk tiers")

    view_df = scored
    if query:
        view_df = view_df[view_df["name"].str.contains(query, case=False)]
    if cats:
        view_df = view_df[view_df["category"].isin(cats)]
    if tiers:
        view_df = view_df[view_df["risk_tier"].isin(tiers)]

    if view_df.empty:
        st.warning("No merchants match those filters.")
        st.stop()

    view = st.radio("View", ["🏆 Ranking", "💸 Revenue-at-risk map"],
                    horizontal=True, label_visibility="collapsed")

    if view == "💸 Revenue-at-risk map":
        # Treemap: box AREA = dollars at risk, COLOR = friction score.
        # Big dark boxes = the expensive problems.
        fig = px.treemap(
            view_df, path=["category", "name"], values="revenue_at_risk_monthly",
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
            view_df.sort_values("friction_score"),   # smallest at bottom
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

    show = view_df[["merchant_id", "name", "category", "city", "friction_score",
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
        result = models.simulate_fix(merchants, issues, pick, user_weights)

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
            merchants, issues[issues["issue_type"] != pick], user_weights)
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
                    {"range": [0, 40], "color": "rgba(39, 174, 96, 0.18)"},
                    {"range": [40, 70], "color": "rgba(243, 156, 18, 0.18)"},
                    {"range": [70, 100], "color": "rgba(214, 48, 49, 0.20)"},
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

# -------------------------------------------------------- tab 6: action plan
with tab6:
    st.subheader("This week's ops brief — written by the data")

    # 1. The single best systemic fix: simulate every issue type, keep the
    #    one that protects the most revenue.
    all_types = sorted(issues["issue_type"].unique()) if not issues.empty else []
    best_fix = None
    for t in all_types:
        sim = models.simulate_fix(merchants, issues, t, user_weights)
        if best_fix is None or sim["revenue_protected_annual"] > best_fix["revenue_protected_annual"]:
            best_fix = sim

    # 2. Merchants to act on, from the recommendation logic
    recs = [models.retain_or_invest_recommendation(r) for _, r in scored.iterrows()]
    by_id = scored.set_index("merchant_id")
    save_list = [r for r in recs if r["recommendation"] == "Invest & fix"]
    save_list.sort(key=lambda r: -by_id.loc[r["merchant_id"], "revenue_at_risk_monthly"])
    offboard_list = [r for r in recs
                     if r["recommendation"] == "Consider offboarding conversation"]

    lines = [f"# Merchant Ops Brief — {pd.Timestamp.now():%B %d, %Y}", ""]

    if best_fix and best_fix["revenue_protected_annual"] > 0:
        st.error(
            f"**#1 systemic fix: {best_fix['issue_type']}** — eliminating it "
            f"protects **${best_fix['revenue_protected_annual']:,.0f}/yr** of "
            f"revenue at risk across {best_fix['merchants_affected']} merchants."
        )
        lines += [f"## #1 systemic fix: {best_fix['issue_type']}",
                  f"Protects ${best_fix['revenue_protected_annual']:,.0f}/yr "
                  f"across {best_fix['merchants_affected']} merchants.", ""]

    if save_list:
        st.markdown("#### 🟢 Save these merchants (highest dollars first)")
        lines.append("## Save these merchants")
        for r in save_list[:3]:
            row = by_id.loc[r["merchant_id"]]
            driver = models.merchant_main_driver(issues, r["merchant_id"])
            fix = f" Start with **{driver['main_issue_type']}**." if driver else ""
            st.success(f"**{row['name']}** — ${row['revenue_at_risk_monthly']:,.0f}/mo "
                       f"at risk (score {row['friction_score']:.0f}).{fix}")
            lines.append(f"- {row['name']}: ${row['revenue_at_risk_monthly']:,.0f}/mo "
                         f"at risk, start with "
                         f"{driver['main_issue_type'] if driver else 'top issues'}")
        lines.append("")

    if offboard_list:
        st.markdown("#### 🔴 Honest-conversation list")
        lines.append("## Consider offboarding conversation")
        for r in offboard_list:
            row = by_id.loc[r["merchant_id"]]
            st.warning(f"**{row['name']}** — score {row['friction_score']:.0f}, "
                       f"${row['monthly_revenue']:,.0f}/mo revenue, "
                       f"{row['months_on_platform']:.0f} months on platform.")
            lines.append(f"- {row['name']}: score {row['friction_score']:.0f}, "
                         f"${row['monthly_revenue']:,.0f}/mo")
        lines.append("")

    total_rar = scored["revenue_at_risk_monthly"].sum()
    lines += ["## Platform snapshot",
              f"- Total revenue at risk: ${total_rar:,.0f}/mo",
              f"- High-risk merchants: {int((scored['friction_score'] >= 70).sum())}",
              f"- Open issues: {int(scored['unresolved_count'].sum())}"]

    st.download_button(
        "⬇️ Download this brief (Markdown)",
        data="\n".join(lines),
        file_name=f"ops_brief_{pd.Timestamp.now():%Y%m%d}.md",
        mime="text/markdown",
    )
    st.caption("The brief regenerates from whatever data source and scoring "
               "weights are active — change the sliders and it rewrites itself.")

# ------------------------------------------------------------------- footer
st.markdown("""
<div class="appfooter">
  Built by <a href="https://www.linkedin.com/in/riddhimandeka">Riddhiman Deka</a>
  · SQL + Python + Streamlit + FastAPI · Portfolio demonstration project —
  not affiliated with any delivery platform
</div>
""", unsafe_allow_html=True)
