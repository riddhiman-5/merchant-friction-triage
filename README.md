# Merchant Friction & Retention Triage Tool

A decision-support tool for a delivery platform's merchant strategy team. It flags which merchants are showing signs of frustration — order errors, payout delays, app issues, slow support — **before** it turns into churn, and helps the team decide what to fix first and whether a struggling merchant is worth investing in or worth an honest offboarding conversation.

> **Note:** This is a portfolio demonstration project, not a claim to replace any real internal system. It exists to show how I think about the problem using SQL, Python, and a dashboard — and it's built to accept real data through three paths: CSV upload, a REST API, or a data warehouse connector.

## The business problem

Merchant churn on a delivery platform is rarely sudden. A merchant who leaves usually spent months accumulating friction first: a payout that arrived late, an order that got refunded because the app dropped an item, a support ticket that sat open for a week. Each incident is small; the pattern is the signal. Most teams see the pattern only in the exit interview.

This tool turns that pattern into a ranked queue. Instead of "who complained loudest this week," the team gets "who is quietly accumulating the most friction relative to how much their business is worth to us."

## What it does

**Risk Ranking** — every merchant gets a 0–100 friction score, ranked worst-first, with risk tiers (High ≥70, Medium 40–69, Low <40).

**Root Cause Breakdown** — which issue *type* drives the most friction platform-wide, so an ops team can fix the system, not just the symptom.

**What-If Simulator** — "if we eliminated payout delays entirely, average friction would drop by X points, and here are the three merchants who'd benefit most." Turns a fix into a business case.

**Invest vs. Offboard + Peer Benchmark** — a plain-language triage call per merchant (Invest & fix / Monitor / Consider offboarding conversation), with the merchant's revenue at risk in dollars, their single biggest friction driver, their worst recent reviews, and a comparison against healthy same-category peers.

**Customer Voice** — star ratings and review text join the ops data: a friction-vs-rating scatter (the early-warning window is high friction with a still-decent rating), complaint themes mined from negative reviews via keyword matching, and the platform's worst recent reviews verbatim.

**Dollars, not points** — every friction tier maps to an estimated churn probability (Low 5% / Medium 20% / High 45%), so the tool reports **revenue at risk in dollars**: per merchant, platform-wide, and in the what-if simulator ("eliminating payout delays protects $X/year"). A real deployment would fit these probabilities against actually-churned merchants.

## How the friction score works

Five weighted components, each normalized 0–1 against a fixed cap, summed to 0–100:

| Component | Weight | What it captures | Caps out at |
|---|---|---|---|
| Issue frequency | 25% | Issues per month on platform | 6/month |
| Severity | 20% | Average issue severity (1–5) | 5 |
| Unresolved backlog | 20% | Issues open right now | 5 open |
| Resolution speed | 15% | Avg hours-to-resolve | 72 hours |
| Order trend | 20% | Order decline vs 3 months ago | −50% |

**Why these weights:** frequency gets the most weight because repeated small failures erode trust faster than one bad incident; the order trend gets 20% because it's the merchant *voting with their behavior* — the only component that measures consequence rather than cause. Resolution speed gets the least because a slow fix is better than no fix (the unresolved backlog is penalized separately, and a merchant whose issues *never* get resolved takes the maximum resolution penalty).

**Why fixed caps instead of relative normalization:** scores stay comparable across time and across datasets. A merchant scoring 80 means the same thing next quarter, which matters if the score drives a workflow.

**The invest-vs-offboard logic** is deliberately two-dimensional: friction alone never triggers an offboarding recommendation. A high-friction merchant doing $10K+/month or with 12+ months of tenure gets "Invest & fix" — the friction is *our* problem to solve. Only high friction combined with low value and short tenure suggests the relationship may not be worth the support cost.

## Project structure

```
schema.sql             SQLite schema: merchants + issues
seed_data.py           Creates data/triage.db with 12 sample merchants, ~90 issues
models.py              Pure pandas logic — no UI, shared by dashboard and API
app.py                 Streamlit dashboard (4 tabs, sample data or CSV upload)
api.py                 FastAPI service — POST /analyze, same logic as dashboard
warehouse_connector.py Snowflake connector template (documented, inactive)
test_models.py         13 pytest tests with hand-checkable inputs
sample_data/           merchants.csv + issues.csv to try the upload path
```

## Run it

```bash
pip install -r requirements.txt
python seed_data.py            # creates data/triage.db
streamlit run app.py           # dashboard at localhost:8501
uvicorn api:app --reload       # API at localhost:8000/docs
pytest test_models.py -v       # 13 tests
```

### API example

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "merchants": [{"merchant_id": "M1", "name": "Test Pizza", "category": "Pizza",
                   "city": "Chicago", "monthly_orders": 200, "avg_order_value": 25.0,
                   "months_on_platform": 8, "order_trend_pct": -15.0}],
    "issues": [{"issue_id": "I1", "merchant_id": "M1", "issue_type": "payout_delay",
                "severity": 4, "reported_at": "2026-07-01T10:00:00"}]
  }'
```

## Deploy (Streamlit Community Cloud, free)

1. Push this repo to GitHub (public).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub.
3. New app → pick this repo → main file `app.py` → Deploy.

That's it — the app seeds its own sample database on first run, so nothing else is needed.

## What I'd do differently with real data

- **Category-level baselines** — a 2-hour resolution is great for menu issues, terrible for payout failures. Caps should vary by issue type and merchant category.
- **Survivorship correction** — this scores current merchants only. Training weights against *actually churned* merchants would validate (or correct) my hand-picked weights.
- **Seasonality** — a -20% order trend in January means something different than in July. Trend should be measured against category-seasonal expectations.
- **Cost side of the ledger** — the invest/offboard call uses revenue as the value proxy; real triage would net out support cost per merchant.

## Data paths

1. **Sample data** — bundled, deterministic, run `seed_data.py`.
2. **CSV upload** — dashboard sidebar, column-validated before running.
3. **API** — `POST /analyze` with JSON payloads, schema-validated by pydantic.
4. **Warehouse** — connect *your own* database from the dashboard sidebar: PostgreSQL, MySQL, Snowflake, Redshift, or any SQLAlchemy-compatible engine via a raw connection URL. Credentials are used in-memory for the session only — never stored or logged. Headless use: set the `WAREHOUSE_URL` environment variable.
