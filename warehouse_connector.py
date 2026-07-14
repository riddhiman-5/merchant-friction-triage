"""
Snowflake warehouse connector — the third data path (after CSV upload and API).

Two ways to supply credentials:

1. In the dashboard: the "Connect warehouse" option in app.py's sidebar
   passes a config dict straight to fetch_merchants_and_issues(). The
   credentials live only in memory for that session — never written to
   disk, never logged, never committed.

2. Via environment variables (for scheduled/headless use):
       SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD,
       SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE, SNOWFLAKE_SCHEMA

Requires:  pip install snowflake-connector-python
(imported lazily — the rest of the app runs fine without it installed)

Usage:
    from warehouse_connector import fetch_merchants_and_issues
    merchants, issues = fetch_merchants_and_issues()          # env vars
    merchants, issues = fetch_merchants_and_issues(config)    # UI dict
"""

import os

import pandas as pd

REQUIRED_KEYS = ["account", "user", "password", "warehouse", "database", "schema"]

ENV_VAR_MAP = {key: f"SNOWFLAKE_{key.upper()}" for key in REQUIRED_KEYS}

MERCHANTS_QUERY = """
SELECT merchant_id, name, category, city, monthly_orders,
       avg_order_value, months_on_platform, order_trend_pct
FROM merchants
"""

ISSUES_QUERY = """
SELECT issue_id, merchant_id, issue_type, severity,
       reported_at, resolved_at, resolution_hours
FROM issues
"""


def _resolve_config(config: dict | None) -> dict:
    """Use the explicit config if given, otherwise fall back to env vars."""
    if config is None:
        config = {k: os.environ.get(v) for k, v in ENV_VAR_MAP.items()}
    missing = [k for k in REQUIRED_KEYS if not config.get(k)]
    if missing:
        raise RuntimeError(
            f"Snowflake connection is missing: {missing}. Provide them in the "
            "dashboard form, or set the SNOWFLAKE_* environment variables "
            "(see the module docstring)."
        )
    return config


def _get_connection(config: dict | None = None):
    cfg = _resolve_config(config)
    try:
        import snowflake.connector  # imported lazily; optional dependency
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "The snowflake-connector-python package is not installed. "
            "Run: pip install snowflake-connector-python"
        ) from exc

    return snowflake.connector.connect(
        account=cfg["account"],
        user=cfg["user"],
        password=cfg["password"],
        warehouse=cfg["warehouse"],
        database=cfg["database"],
        schema=cfg["schema"],
    )


def fetch_merchants_and_issues(config: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pull both tables from Snowflake as DataFrames ready for models.py."""
    conn = _get_connection(config)
    try:
        merchants = pd.read_sql(MERCHANTS_QUERY, conn)
        issues = pd.read_sql(ISSUES_QUERY, conn)
    finally:
        conn.close()
    # Snowflake returns UPPERCASE column names; models.py expects lowercase
    merchants.columns = merchants.columns.str.lower()
    issues.columns = issues.columns.str.lower()
    return merchants, issues
