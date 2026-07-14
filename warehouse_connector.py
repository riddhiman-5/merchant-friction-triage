"""
Snowflake warehouse connector — DOCUMENTED TEMPLATE, INTENTIONALLY INACTIVE.

This shows the third data path (CSV upload and API being the other two):
pulling merchants and issues straight from a data warehouse. It is NOT
wired into app.py or api.py and will raise immediately unless real
credentials are provided via environment variables:

    SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD,
    SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE, SNOWFLAKE_SCHEMA

Also requires:  pip install snowflake-connector-python

Usage (once credentials exist):
    from warehouse_connector import fetch_merchants_and_issues
    merchants, issues = fetch_merchants_and_issues()
    scored = models.compute_friction_scores(merchants, issues)
"""

import os

import pandas as pd

REQUIRED_ENV_VARS = [
    "SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD",
    "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE", "SNOWFLAKE_SCHEMA",
]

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


def _check_configured() -> None:
    missing = [v for v in REQUIRED_ENV_VARS if not os.environ.get(v)]
    if missing:
        raise RuntimeError(
            "Snowflake connector is not configured. Missing environment "
            f"variables: {missing}. This is a template — see the module "
            "docstring for setup instructions."
        )


def _get_connection():
    _check_configured()
    import snowflake.connector  # imported lazily; not a hard dependency

    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
        database=os.environ["SNOWFLAKE_DATABASE"],
        schema=os.environ["SNOWFLAKE_SCHEMA"],
    )


def fetch_merchants_and_issues() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pull both tables from Snowflake as DataFrames ready for models.py."""
    conn = _get_connection()
    try:
        merchants = pd.read_sql(MERCHANTS_QUERY, conn)
        issues = pd.read_sql(ISSUES_QUERY, conn)
    finally:
        conn.close()
    merchants.columns = merchants.columns.str.lower()
    issues.columns = issues.columns.str.lower()
    return merchants, issues
