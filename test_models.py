"""
Tests for models.py — small, hand-checkable inputs.

Run:  pytest test_models.py -v
"""

import pandas as pd
import pytest

import models


def make_merchants(rows):
    cols = ["merchant_id", "name", "category", "city", "monthly_orders",
            "avg_order_value", "months_on_platform", "order_trend_pct"]
    return pd.DataFrame(rows, columns=cols)


def make_issues(rows):
    cols = ["issue_id", "merchant_id", "issue_type", "severity",
            "reported_at", "resolved_at", "resolution_hours"]
    return pd.DataFrame(rows, columns=cols)


EMPTY_ISSUES = make_issues([])


# ------------------------------------------------------- compute_friction_scores

def test_no_issues_flat_trend_scores_zero():
    merchants = make_merchants([["M1", "Calm Cafe", "Pizza", "Chicago", 100, 25.0, 12, 0.0]])
    scored = models.compute_friction_scores(merchants, EMPTY_ISSUES)
    assert scored.loc[0, "friction_score"] == 0.0
    assert scored.loc[0, "risk_tier"] == "Low"


def test_trend_only_component():
    # No issues, orders down 50% -> only trend contributes: 100 * 0.20 * 1.0 = 20
    merchants = make_merchants([["M1", "Sliding Sushi", "Sushi", "Chicago", 100, 25.0, 12, -50.0]])
    scored = models.compute_friction_scores(merchants, EMPTY_ISSUES)
    assert scored.loc[0, "friction_score"] == pytest.approx(20.0)


def test_worst_case_merchant_scores_100():
    # 1 month on platform, 6 issues (freq cap), all severity 5, all unresolved
    # (>=5 cap), nothing ever resolved (resolution=1.0), trend -50 (cap).
    merchants = make_merchants([["M1", "On Fire", "Pizza", "Chicago", 50, 20.0, 1, -50.0]])
    issues = make_issues([
        [f"I{i}", "M1", "order_error", 5, "2026-07-01T10:00:00", None, None]
        for i in range(6)
    ])
    scored = models.compute_friction_scores(merchants, issues)
    assert scored.loc[0, "friction_score"] == pytest.approx(100.0)
    assert scored.loc[0, "risk_tier"] == "High"


def test_ranking_order():
    merchants = make_merchants([
        ["M1", "Healthy", "Pizza", "Chicago", 500, 25.0, 24, 5.0],
        ["M2", "Struggling", "Pizza", "Chicago", 100, 25.0, 3, -40.0],
    ])
    issues = make_issues([
        ["I1", "M2", "payout_delay", 4, "2026-07-01T10:00:00", None, None],
        ["I2", "M2", "payout_delay", 5, "2026-07-02T10:00:00", None, None],
    ])
    scored = models.compute_friction_scores(merchants, issues)
    assert scored.loc[0, "merchant_id"] == "M2"  # sorted worst-first
    assert scored.loc[0, "friction_score"] > scored.loc[1, "friction_score"]


# ------------------------------------------------------- issue_type_breakdown

def test_breakdown_contribution_math():
    # order_error: severities 3+5=8, 1 unresolved -> 8 + 2*1 = 10
    # app_issue:   severity 2, resolved        -> 2 + 0     = 2
    issues = make_issues([
        ["I1", "M1", "order_error", 3, "2026-07-01T10:00:00", "2026-07-01T14:00:00", 4.0],
        ["I2", "M1", "order_error", 5, "2026-07-02T10:00:00", None, None],
        ["I3", "M2", "app_issue", 2, "2026-07-03T10:00:00", "2026-07-03T12:00:00", 2.0],
    ])
    out = models.issue_type_breakdown(issues)
    assert out.loc[0, "issue_type"] == "order_error"
    assert out.loc[0, "friction_contribution"] == 10
    assert out.loc[1, "friction_contribution"] == 2
    # shares: 10/12 and 2/12
    assert out.loc[0, "pct_of_total"] == pytest.approx(83.3, abs=0.1)


def test_breakdown_empty_issues():
    out = models.issue_type_breakdown(EMPTY_ISSUES)
    assert out.empty


# ------------------------------------------------------- simulate_fix

def test_simulate_fix_removes_all_friction_from_only_type():
    merchants = make_merchants([["M1", "Fixable", "Pizza", "Chicago", 100, 25.0, 12, 0.0]])
    issues = make_issues([
        ["I1", "M1", "payout_delay", 4, "2026-07-01T10:00:00", None, None],
    ])
    result = models.simulate_fix(merchants, issues, "payout_delay")
    assert result["avg_score_after"] == 0.0  # only issue type gone, flat trend
    assert result["avg_score_before"] > 0
    assert result["merchants_affected"] == 1
    assert result["avg_improvement"] == pytest.approx(
        result["avg_score_before"] - result["avg_score_after"])


def test_simulate_fix_unrelated_type_changes_nothing():
    merchants = make_merchants([["M1", "Steady", "Pizza", "Chicago", 100, 25.0, 12, -10.0]])
    issues = make_issues([
        ["I1", "M1", "app_issue", 3, "2026-07-01T10:00:00", "2026-07-02T10:00:00", 24.0],
    ])
    result = models.simulate_fix(merchants, issues, "payout_delay")
    assert result["avg_improvement"] == 0.0
    assert result["merchants_affected"] == 0


# ------------------------------------------------------- retain_or_invest

def test_high_friction_high_value_invest():
    row = {"merchant_id": "M1", "friction_score": 85.0, "monthly_orders": 1000,
           "avg_order_value": 30.0, "months_on_platform": 24, "order_trend_pct": -20.0}
    rec = models.retain_or_invest_recommendation(row)
    assert rec["recommendation"] == "Invest & fix"


def test_high_friction_low_value_offboard():
    row = {"merchant_id": "M2", "friction_score": 85.0, "monthly_orders": 50,
           "avg_order_value": 15.0, "months_on_platform": 2, "order_trend_pct": -30.0}
    rec = models.retain_or_invest_recommendation(row)
    assert rec["recommendation"] == "Consider offboarding conversation"


def test_moderate_and_low_friction_monitor():
    for score in (55.0, 10.0):
        row = {"merchant_id": "M3", "friction_score": score, "monthly_orders": 300,
               "avg_order_value": 25.0, "months_on_platform": 10, "order_trend_pct": 0.0}
        rec = models.retain_or_invest_recommendation(row)
        assert rec["recommendation"] == "Monitor"
        assert rec["rationale"]  # plain-language explanation present


# ------------------------------------------------------- peer_benchmark

def test_peer_benchmark_finds_biggest_gap():
    merchants = make_merchants([
        ["M1", "Struggler", "Pizza", "Chicago", 100, 25.0, 10, -30.0],
        ["M2", "Healthy Peer", "Pizza", "Chicago", 500, 25.0, 20, 5.0],
        ["M3", "Other Cuisine", "Sushi", "Chicago", 400, 30.0, 15, 2.0],
    ])
    # M1: 5 payout_delay issues in 10 months (0.5/mo); peer M2 has 1 in 20 (0.05/mo)
    issues = make_issues(
        [[f"I{i}", "M1", "payout_delay", 4, "2026-07-01T10:00:00", None, None]
         for i in range(5)]
        + [["I9", "M2", "payout_delay", 2, "2026-07-01T10:00:00",
            "2026-07-01T14:00:00", 4.0]]
    )
    bench = models.peer_benchmark(merchants, issues, "M1")
    assert bench["biggest_gap_type"] == "payout_delay"
    assert bench["peer_count"] == 1  # only same-category M2; M3 excluded
    assert bench["gaps_by_issue_type"]["payout_delay"]["target_rate"] == pytest.approx(0.5)
    assert bench["gaps_by_issue_type"]["payout_delay"]["peer_rate"] == pytest.approx(0.05)
    assert bench["target_score"] > bench["peer_avg_score"]


def test_peer_benchmark_unknown_merchant():
    merchants = make_merchants([["M1", "Solo", "Pizza", "Chicago", 100, 25.0, 10, 0.0]])
    bench = models.peer_benchmark(merchants, EMPTY_ISSUES, "NOPE")
    assert "error" in bench
