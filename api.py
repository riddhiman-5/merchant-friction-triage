"""
Merchant Friction & Retention Triage — FastAPI service.

Run:  uvicorn api:app --reload
Docs: http://127.0.0.1:8000/docs

POST /analyze — send merchant + issue JSON, get back scored results with
recommendations. Same models.py logic as the Streamlit dashboard.
"""

from typing import Optional

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import models

app = FastAPI(
    title="Merchant Friction Triage API",
    description="Scores merchant friction and returns retention recommendations. "
                "Portfolio demonstration project.",
    version="1.0.0",
)


class MerchantIn(BaseModel):
    merchant_id: str
    name: str
    category: str
    city: str
    monthly_orders: int = Field(ge=0)
    avg_order_value: float = Field(ge=0)
    months_on_platform: int = Field(ge=0)
    order_trend_pct: float


class IssueIn(BaseModel):
    issue_id: str
    merchant_id: str
    issue_type: str
    severity: int = Field(ge=1, le=5)
    reported_at: str
    resolved_at: Optional[str] = None
    resolution_hours: Optional[float] = None


class AnalyzeRequest(BaseModel):
    merchants: list[MerchantIn]
    issues: list[IssueIn] = []


@app.get("/")
def root():
    return {"service": "merchant-friction-triage", "endpoint": "POST /analyze"}


@app.post("/analyze")
def analyze(payload: AnalyzeRequest):
    if not payload.merchants:
        raise HTTPException(status_code=422, detail="At least one merchant is required.")

    merchants = pd.DataFrame([m.model_dump() for m in payload.merchants])
    if payload.issues:
        issues = pd.DataFrame([i.model_dump() for i in payload.issues])
    else:
        issues = pd.DataFrame(columns=models.REQUIRED_ISSUE_COLS)

    known = set(merchants["merchant_id"])
    orphans = sorted(set(issues["merchant_id"]) - known) if not issues.empty else []
    if orphans:
        raise HTTPException(
            status_code=422,
            detail=f"Issues reference unknown merchant_ids: {orphans}",
        )

    scored = models.compute_friction_scores(merchants, issues)
    results = []
    for _, row in scored.iterrows():
        rec = models.retain_or_invest_recommendation(row)
        driver = models.merchant_main_driver(issues, row["merchant_id"])
        results.append({
            "merchant_id": row["merchant_id"],
            "name": row["name"],
            "friction_score": float(row["friction_score"]),
            "risk_tier": row["risk_tier"],
            "issue_count": int(row["issue_count"]),
            "unresolved_count": int(row["unresolved_count"]),
            "churn_probability": float(row["churn_probability"]),
            "revenue_at_risk_monthly": float(row["revenue_at_risk_monthly"]),
            "main_friction_driver": driver["main_issue_type"] if driver else None,
            "recommendation": rec["recommendation"],
            "rationale": rec["rationale"],
        })

    breakdown = models.issue_type_breakdown(issues)
    return {
        "merchants_scored": len(results),
        "results": results,
        "issue_type_breakdown": breakdown.to_dict("records"),
    }
