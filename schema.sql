-- Merchant Friction & Retention Triage Tool
-- SQLite schema: two tables, merchants and issues.

DROP TABLE IF EXISTS reviews;
DROP TABLE IF EXISTS issues;
DROP TABLE IF EXISTS merchants;

CREATE TABLE merchants (
    merchant_id        TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    category           TEXT NOT NULL,          -- e.g. Pizza, Sushi, Grocery
    city               TEXT NOT NULL,
    monthly_orders     INTEGER NOT NULL,       -- current monthly order volume
    avg_order_value    REAL NOT NULL,          -- USD
    months_on_platform INTEGER NOT NULL,
    order_trend_pct    REAL NOT NULL           -- % change in orders vs 3 months ago (negative = shrinking)
);

CREATE TABLE issues (
    issue_id         TEXT PRIMARY KEY,
    merchant_id      TEXT NOT NULL REFERENCES merchants(merchant_id),
    issue_type       TEXT NOT NULL,            -- order_error | payout_delay | app_issue | slow_support
    severity         INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 5),
    reported_at      TEXT NOT NULL,            -- ISO timestamp
    resolved_at      TEXT,                     -- NULL if still open
    resolution_hours REAL                      -- NULL if still open
);

CREATE INDEX idx_issues_merchant ON issues(merchant_id);
CREATE INDEX idx_issues_type ON issues(issue_type);

CREATE TABLE reviews (
    review_id   TEXT PRIMARY KEY,
    merchant_id TEXT NOT NULL REFERENCES merchants(merchant_id),
    rating      INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    review_text TEXT NOT NULL,
    created_at  TEXT NOT NULL                -- ISO timestamp
);

CREATE INDEX idx_reviews_merchant ON reviews(merchant_id);
