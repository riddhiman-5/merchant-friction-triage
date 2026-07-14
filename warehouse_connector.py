"""
Warehouse connector — the third data path (after CSV upload and API).

Works with ANY SQLAlchemy-compatible warehouse: PostgreSQL, MySQL,
Snowflake, Redshift, SQLite, BigQuery, ... One code path, because every
engine is addressed the same way — a connection URL:

    postgresql+psycopg2://user:password@host:5432/database
    mysql+pymysql://user:password@host:3306/database
    snowflake://user:password@account/database/schema?warehouse=WH
    sqlite:///data/triage.db                      (yes, even our own sample DB)

Credentials entered in the dashboard live only in memory for that session —
never stored, logged, or written to disk. For headless use, set the
WAREHOUSE_URL environment variable instead.

The base install ships with SQLAlchemy only. Each engine needs its driver;
if it's missing, the error tells you exactly what to pip install.
"""

import os
from urllib.parse import quote_plus

import pandas as pd

# Friendly form-based types in the dashboard. "Other" accepts a raw URL,
# which is what makes this work with ANY warehouse.
DRIVER_HINTS = {
    "PostgreSQL": "psycopg2-binary",
    "Redshift": "psycopg2-binary",
    "MySQL": "pymysql",
    "Snowflake": "snowflake-sqlalchemy snowflake-connector-python",
}

DEFAULT_PORTS = {"PostgreSQL": 5432, "Redshift": 5439, "MySQL": 3306}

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


def build_url(db_type: str, *, user: str = "", password: str = "", host: str = "",
              port: str = "", database: str = "", account: str = "",
              schema: str = "", warehouse: str = "") -> str:
    """Assemble a SQLAlchemy URL from form fields for the supported types.

    Passwords are URL-quoted so special characters (@, :, /) don't break
    the URL structure.
    """
    pw = quote_plus(password)
    if db_type in ("PostgreSQL", "Redshift"):
        return f"postgresql+psycopg2://{user}:{pw}@{host}:{port or DEFAULT_PORTS[db_type]}/{database}"
    if db_type == "MySQL":
        return f"mysql+pymysql://{user}:{pw}@{host}:{port or DEFAULT_PORTS['MySQL']}/{database}"
    if db_type == "Snowflake":
        url = f"snowflake://{user}:{pw}@{account}/{database}"
        if schema:
            url += f"/{schema}"
        if warehouse:
            url += f"?warehouse={warehouse}"
        return url
    raise ValueError(f"Unsupported type '{db_type}' — use a raw SQLAlchemy URL instead.")


def fetch_merchants_and_issues(url: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pull the merchants and issues tables from any warehouse via its URL.

    Falls back to the WAREHOUSE_URL environment variable when no URL is given.
    """
    url = url or os.environ.get("WAREHOUSE_URL")
    if not url:
        raise RuntimeError(
            "No warehouse URL provided. Enter one in the dashboard, or set "
            "the WAREHOUSE_URL environment variable."
        )

    try:
        from sqlalchemy import create_engine
    except ModuleNotFoundError as exc:
        raise RuntimeError("SQLAlchemy is not installed. Run: pip install sqlalchemy") from exc

    try:
        engine = create_engine(url)
        with engine.connect() as conn:
            merchants = pd.read_sql(MERCHANTS_QUERY, conn)
            issues = pd.read_sql(ISSUES_QUERY, conn)
    except ModuleNotFoundError as exc:
        # The URL was fine but its driver isn't installed — name the fix.
        hints = ", ".join(sorted(set(DRIVER_HINTS.values())))
        raise RuntimeError(
            f"Database driver missing for this URL ({exc.name}). "
            f"Install the driver for your warehouse, e.g.: pip install {hints}"
        ) from exc

    # Some warehouses (Snowflake) return UPPERCASE column names
    merchants.columns = merchants.columns.str.lower()
    issues.columns = issues.columns.str.lower()
    return merchants, issues
