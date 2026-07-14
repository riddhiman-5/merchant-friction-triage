"""
Pure analysis logic for the Merchant Friction & Retention Triage Tool.

No UI, no I/O — every function takes pandas DataFrames (or a scored row)
and returns plain results, so the same code backs the Streamlit dashboard,
the FastAPI endpoint, and the tests.

Expected columns
----------------
merchants: merchant_id, name, category, city, monthly_orders,
           avg_order_value, months_on_platform, order_trend_pct
issues:    issue_id, merchant_id, issue_type, severity,
           reported_at, resolved_at (nullable), resolution_hours (nullable)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Scoring configuration — tune here, not inside functions.
# ---------------------------------------------------------------------------

WEIGHTS = {
    "frequency": 0.25,   # how often issues occur, per month on platform
    "severity": 0.20,    # how bad the average issue is
    "unresolved": 0.20,  # open issues sitting in the queue right now
    "resolution": 0.15,  # how slowly resolved issues got fixed
    "trend": 0.20,       # shrinking order volume = frustration showing up in behavior
}

# Values at (or beyond) which a component maxes out at 1.0.
CAPS = {
    "issues_per_month": 6.0,
    "unresolved_count": 5.0,
    "resolution_hours": 72.0,
    "trend_drop_pct": 50.0,   # a 50% order decline maxes the trend component
}

REQUIRED_MERCHANT_COLS = [
    "merchant_id", "name", "category", "city", "monthly_orders",
    "avg_order_value", "months_on_platform", "order_trend_pct",
]
REQUIRED_ISSUE_COLS = [
    "issue_id", "merchant_id", "issue_type", "severity",
    "reported_at", "resolved_at", "resolution_hours",
]
REQUIRED_REVIEW_COLS = [
    "review_id", "merchant_id", "rating", "review_text", "created_at",
]

# Friction score -> estimated churn probability over the next quarter.
# Deliberately a simple, explainable tier mapping (a real version would be
# fit against actually-churned merchants).
CHURN_PROBABILITY = {"Low": 0.05, "Medium": 0.20, "High": 0.45}

# Complaint themes mined from negative review text (case-insensitive keywords).
COMPLAINT_THEMES = {
    "late delivery": ["late", "waited", "an hour", "90 minutes", "slow"],
    "wrong or missing items": ["wrong", "missing", "someone else's", "incorrect"],
    "cold food": ["cold", "soggy", "stale"],
    "rude service": ["rude", "unprofessional", "attitude"],
    "app or billing problems": ["app", "glitch", "charged", "refund"],
}


def validate_columns(df: pd.DataFrame, required: list[str], label: str) -> list[str]:
    """Return a list of missing column names (empty list = valid)."""
    missing = [c for c in required if c not in df.columns]
    return [f"{label}: missing column '{c}'" for c in missing]


# ---------------------------------------------------------------------------
# 1. Friction scores
# ---------------------------------------------------------------------------

def compute_friction_scores(merchants: pd.DataFrame, issues: pd.DataFrame,
                            weights: dict | None = None) -> pd.DataFrame:
    """Weighted 0-100 friction score per merchant.

    `weights` overrides the default WEIGHTS (same keys); any mix of values
    works — they're normalized to sum to 1, so sliders in the UI can pass
    raw values.

    Components (each normalized to 0-1 against fixed caps, then weighted):
      frequency  — issues per month on platform
      severity   — average issue severity (1-5 mapped to 0-1)
      unresolved — count of currently open issues
      resolution — average hours-to-resolve for resolved issues
                   (a merchant with issues but nothing ever resolved gets 1.0)
      trend      — order decline; positive/flat trends contribute 0
    """
    w = dict(weights) if weights else dict(WEIGHTS)
    total_w = sum(w.values()) or 1.0
    w = {k: v / total_w for k, v in w.items()}

    m = merchants.copy()

    if issues.empty:
        agg = pd.DataFrame(columns=["merchant_id", "issue_count", "avg_severity",
                                    "unresolved_count", "avg_resolution_hours"])
    else:
        iss = issues.copy()
        iss["is_open"] = iss["resolved_at"].isna()
        agg = iss.groupby("merchant_id").agg(
            issue_count=("issue_id", "count"),
            avg_severity=("severity", "mean"),
            unresolved_count=("is_open", "sum"),
            avg_resolution_hours=("resolution_hours", "mean"),  # NaN-safe: open issues have NaN
        ).reset_index()

    m = m.merge(agg, on="merchant_id", how="left")
    for col in ["issue_count", "avg_severity", "unresolved_count", "avg_resolution_hours"]:
        m[col] = pd.to_numeric(m[col], errors="coerce")
    m["issue_count"] = m["issue_count"].fillna(0).astype(int)
    m["unresolved_count"] = m["unresolved_count"].fillna(0).astype(int)

    months = m["months_on_platform"].clip(lower=1)
    m["issues_per_month"] = m["issue_count"] / months

    # Component scores, each in [0, 1]
    freq = (m["issues_per_month"] / CAPS["issues_per_month"]).clip(0, 1)

    sev = ((m["avg_severity"] - 1) / 4).clip(0, 1).fillna(0)

    unres = (m["unresolved_count"] / CAPS["unresolved_count"]).clip(0, 1)

    res = (m["avg_resolution_hours"] / CAPS["resolution_hours"]).clip(0, 1)
    # Has issues but none ever resolved -> worst resolution score; no issues -> 0.
    res = res.where(~(m["avg_resolution_hours"].isna() & (m["issue_count"] > 0)), 1.0)
    res = res.fillna(0)

    trend = (-m["order_trend_pct"] / CAPS["trend_drop_pct"]).clip(0, 1)

    # Expose the components (0-100 each) so the UI can show WHY a merchant
    # scores high — e.g. the "friction fingerprint" radar chart.
    m["comp_frequency"] = (100 * freq).round(1)
    m["comp_severity"] = (100 * sev).round(1)
    m["comp_unresolved"] = (100 * unres).round(1)
    m["comp_resolution"] = (100 * res).round(1)
    m["comp_trend"] = (100 * trend).round(1)

    m["friction_score"] = (
        100 * (w["frequency"] * freq
               + w["severity"] * sev
               + w["unresolved"] * unres
               + w["resolution"] * res
               + w["trend"] * trend)
    ).round(1)

    m["risk_tier"] = pd.cut(
        m["friction_score"], bins=[-0.1, 40, 70, 100.1],
        labels=["Low", "Medium", "High"],
    ).astype(str)

    # The financial layer: friction -> churn probability -> dollars at stake.
    m["monthly_revenue"] = m["monthly_orders"] * m["avg_order_value"]
    m["churn_probability"] = m["risk_tier"].map(CHURN_PROBABILITY)
    m["revenue_at_risk_monthly"] = (m["monthly_revenue"] * m["churn_probability"]).round(0)

    return m.sort_values("friction_score", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# 2. Root-cause prioritization
# ---------------------------------------------------------------------------

def issue_type_breakdown(issues: pd.DataFrame) -> pd.DataFrame:
    """Which issue TYPE drives the most friction overall.

    friction_contribution = total severity + 2 x unresolved count,
    so a pile of open severe issues outranks many minor resolved ones.
    """
    if issues.empty:
        return pd.DataFrame(columns=["issue_type", "issue_count", "avg_severity",
                                     "unresolved_count", "friction_contribution",
                                     "pct_of_total"])

    iss = issues.copy()
    iss["is_open"] = iss["resolved_at"].isna()
    out = iss.groupby("issue_type").agg(
        issue_count=("issue_id", "count"),
        avg_severity=("severity", "mean"),
        unresolved_count=("is_open", "sum"),
        severity_sum=("severity", "sum"),
    ).reset_index()

    out["friction_contribution"] = out["severity_sum"] + 2 * out["unresolved_count"]
    total = out["friction_contribution"].sum()
    out["pct_of_total"] = (100 * out["friction_contribution"] / total).round(1) if total else 0.0
    out["avg_severity"] = out["avg_severity"].round(2)

    return (out.drop(columns=["severity_sum"])
               .sort_values("friction_contribution", ascending=False)
               .reset_index(drop=True))


# ---------------------------------------------------------------------------
# 3. What-if simulator
# ---------------------------------------------------------------------------

def simulate_fix(merchants: pd.DataFrame, issues: pd.DataFrame, issue_type: str,
                 weights: dict | None = None) -> dict:
    """If we fixed <issue_type> entirely, how much would average friction improve?"""
    before = compute_friction_scores(merchants, issues, weights)
    remaining = issues[issues["issue_type"] != issue_type]
    after = compute_friction_scores(merchants, remaining, weights)

    avg_before = float(before["friction_score"].mean()) if not before.empty else 0.0
    avg_after = float(after["friction_score"].mean()) if not after.empty else 0.0
    affected = int(issues.loc[issues["issue_type"] == issue_type, "merchant_id"].nunique())

    merged = before[["merchant_id", "name", "friction_score"]].merge(
        after[["merchant_id", "friction_score"]],
        on="merchant_id", suffixes=("_before", "_after"),
    )
    merged["improvement"] = (merged["friction_score_before"] - merged["friction_score_after"]).round(1)
    top = (merged.sort_values("improvement", ascending=False)
                 .head(3)[["merchant_id", "name", "improvement"]]
                 .to_dict("records"))

    # Dollar impact: how much revenue-at-risk does this fix take off the table?
    rar_before = float(before["revenue_at_risk_monthly"].sum())
    rar_after = float(after["revenue_at_risk_monthly"].sum())

    return {
        "issue_type": issue_type,
        "avg_score_before": round(avg_before, 1),
        "avg_score_after": round(avg_after, 1),
        "avg_improvement": round(avg_before - avg_after, 1),
        "merchants_affected": affected,
        "top_beneficiaries": top,
        "revenue_at_risk_before_monthly": round(rar_before, 0),
        "revenue_at_risk_after_monthly": round(rar_after, 0),
        "revenue_protected_monthly": round(rar_before - rar_after, 0),
        "revenue_protected_annual": round((rar_before - rar_after) * 12, 0),
    }


# ---------------------------------------------------------------------------
# 4. Invest vs. offboard recommendation
# ---------------------------------------------------------------------------

def retain_or_invest_recommendation(scored_row) -> dict:
    """Plain-language triage call for one merchant.

    Takes one row from compute_friction_scores() (Series or dict).
    High friction + real business value  -> Invest & fix
    High friction + little value/tenure  -> Consider offboarding conversation
    Everything else                      -> Monitor
    """
    row = dict(scored_row)
    score = float(row["friction_score"])
    monthly_revenue = float(row.get("monthly_orders", 0)) * float(row.get("avg_order_value", 0))
    tenure = float(row.get("months_on_platform", 0))
    trend = float(row.get("order_trend_pct", 0))

    if score >= 70:
        if monthly_revenue >= 10_000 or tenure >= 12:
            rec = "Invest & fix"
            why = (f"High friction (score {score:.0f}) but a merchant worth saving: "
                   f"~${monthly_revenue:,.0f}/mo in order volume and {tenure:.0f} months on "
                   f"the platform. Fixing their top issues should be prioritized before "
                   f"the {abs(trend):.0f}% order decline becomes churn." if trend < 0 else
                   f"High friction (score {score:.0f}) but a merchant worth saving: "
                   f"~${monthly_revenue:,.0f}/mo in order volume and {tenure:.0f} months on "
                   f"the platform. Fix their top issues before frustration turns into churn.")
        else:
            rec = "Consider offboarding conversation"
            why = (f"High friction (score {score:.0f}) with limited upside: "
                   f"~${monthly_revenue:,.0f}/mo and only {tenure:.0f} months of history. "
                   f"Support cost likely exceeds value — have an honest conversation about fit.")
    elif score >= 40:
        rec = "Monitor"
        why = (f"Moderate friction (score {score:.0f}). Not urgent, but watch the trend — "
               f"orders are {'down ' + format(abs(trend), '.0f') + '%' if trend < 0 else 'stable'} "
               f"and unresolved issues should be cleared before they stack up.")
    else:
        rec = "Monitor"
        why = (f"Low friction (score {score:.0f}). Healthy relationship — "
               f"no intervention needed beyond normal check-ins.")

    return {"merchant_id": row.get("merchant_id"), "recommendation": rec, "rationale": why}


# ---------------------------------------------------------------------------
# 5. Peer benchmark
# ---------------------------------------------------------------------------

def peer_benchmark(merchants: pd.DataFrame, issues: pd.DataFrame, target_merchant_id: str) -> dict:
    """Compare one merchant to healthy peers (same category, friction < 40).

    Falls back to all same-category peers if no healthy ones exist.
    Surfaces the issue type with the biggest gap in issues-per-month vs peers.
    """
    scored = compute_friction_scores(merchants, issues)
    target = scored[scored["merchant_id"] == target_merchant_id]
    if target.empty:
        return {"error": f"merchant_id '{target_merchant_id}' not found"}
    target = target.iloc[0]

    same_cat = scored[(scored["category"] == target["category"])
                      & (scored["merchant_id"] != target_merchant_id)]
    peers = same_cat[same_cat["friction_score"] < 40]
    used_fallback = False
    if peers.empty:
        peers = same_cat
        used_fallback = True
    if peers.empty:
        return {"error": f"no peers found in category '{target['category']}'"}

    def rates_per_month(mids: list, months_lookup: pd.Series) -> pd.Series:
        sub = issues[issues["merchant_id"].isin(mids)]
        if sub.empty:
            return pd.Series(dtype=float)
        counts = sub.groupby(["merchant_id", "issue_type"]).size().reset_index(name="n")
        counts["months"] = counts["merchant_id"].map(months_lookup).clip(lower=1)
        counts["rate"] = counts["n"] / counts["months"]
        return counts.groupby("issue_type")["rate"].mean()

    months_lookup = merchants.set_index("merchant_id")["months_on_platform"]
    target_rates = rates_per_month([target_merchant_id], months_lookup)
    peer_rates = rates_per_month(peers["merchant_id"].tolist(), months_lookup)

    all_types = sorted(set(target_rates.index) | set(peer_rates.index))
    gaps = {}
    for t in all_types:
        tr = float(target_rates.get(t, 0.0))
        pr = float(peer_rates.get(t, 0.0))
        gaps[t] = {"target_rate": round(tr, 2), "peer_rate": round(pr, 2),
                   "gap": round(tr - pr, 2)}

    biggest = max(gaps, key=lambda t: gaps[t]["gap"]) if gaps else None

    summary = (
        f"{target['name']} scores {target['friction_score']:.0f} vs a peer average of "
        f"{peers['friction_score'].mean():.0f} across {len(peers)} {target['category']} "
        f"merchant(s)."
    )
    if biggest and gaps[biggest]["gap"] > 0:
        summary += (f" Biggest gap: {biggest} at {gaps[biggest]['target_rate']}/mo vs "
                    f"{gaps[biggest]['peer_rate']}/mo for peers — fix this first.")

    return {
        "target_merchant_id": target_merchant_id,
        "target_name": target["name"],
        "category": target["category"],
        "target_score": float(target["friction_score"]),
        "peer_count": int(len(peers)),
        "peer_avg_score": round(float(peers["friction_score"].mean()), 1),
        "used_fallback_peers": used_fallback,
        "gaps_by_issue_type": gaps,
        "biggest_gap_type": biggest,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 6. Per-merchant main friction driver
# ---------------------------------------------------------------------------

def merchant_main_driver(issues: pd.DataFrame, merchant_id: str) -> dict | None:
    """Which single issue type drives most of THIS merchant's friction.

    Uses the same contribution formula as issue_type_breakdown
    (total severity + 2 x unresolved), scoped to one merchant.
    Returns None if the merchant has no issues.
    """
    mine = issues[issues["merchant_id"] == merchant_id]
    if mine.empty:
        return None

    breakdown = issue_type_breakdown(mine)
    top = breakdown.iloc[0]
    return {
        "merchant_id": merchant_id,
        "main_issue_type": top["issue_type"],
        "contribution_pct": float(top["pct_of_total"]),
        "issue_count": int(top["issue_count"]),
        "unresolved_count": int(top["unresolved_count"]),
    }


# ---------------------------------------------------------------------------
# 7. Customer voice: review metrics + complaint themes
# ---------------------------------------------------------------------------

def review_metrics(reviews: pd.DataFrame) -> pd.DataFrame:
    """Per-merchant rating summary: volume, average, % negative (1-2 stars)."""
    if reviews.empty:
        return pd.DataFrame(columns=["merchant_id", "review_count", "avg_rating",
                                     "pct_negative"])
    r = reviews.copy()
    out = r.groupby("merchant_id").agg(
        review_count=("review_id", "count"),
        avg_rating=("rating", "mean"),
    ).reset_index()
    neg = r[r["rating"] <= 2].groupby("merchant_id").size()
    out["pct_negative"] = (100 * out["merchant_id"].map(neg).fillna(0)
                           / out["review_count"]).round(1)
    out["avg_rating"] = out["avg_rating"].round(2)
    return out


def complaint_themes(reviews: pd.DataFrame, merchant_id: str | None = None) -> pd.DataFrame:
    """Mine negative reviews (rating <= 3) for complaint themes.

    Simple keyword matching — deliberately explainable over clever. Each
    negative review can count toward multiple themes.
    """
    if reviews.empty:
        return pd.DataFrame(columns=["theme", "mentions", "pct_of_negative_reviews"])

    r = reviews if merchant_id is None else reviews[reviews["merchant_id"] == merchant_id]
    negative = r[r["rating"] <= 3]
    if negative.empty:
        return pd.DataFrame(columns=["theme", "mentions", "pct_of_negative_reviews"])

    text = negative["review_text"].str.lower()
    rows = []
    for theme, keywords in COMPLAINT_THEMES.items():
        hits = text.apply(lambda t: any(k in t for k in keywords)).sum()
        if hits:
            rows.append({"theme": theme, "mentions": int(hits),
                         "pct_of_negative_reviews": round(100 * hits / len(negative), 1)})

    return (pd.DataFrame(rows)
              .sort_values("mentions", ascending=False)
              .reset_index(drop=True)
            if rows else
            pd.DataFrame(columns=["theme", "mentions", "pct_of_negative_reviews"]))
