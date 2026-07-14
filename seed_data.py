"""
Creates data/triage.db with example merchants and issues.

Run:  python seed_data.py
Deterministic (fixed random seed) so demos are repeatable.
"""

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "data" / "triage.db"
SCHEMA_PATH = HERE / "schema.sql"

random.seed(42)

ISSUE_TYPES = ["order_error", "payout_delay", "app_issue", "slow_support"]

# (id, name, category, city, monthly_orders, aov, months, trend_pct, issue_profile)
# issue_profile: (n_issues, severity_range, pct_unresolved, resolution_hours_range)
MERCHANTS = [
    ("M001", "Tony's Pizzeria",      "Pizza",   "Chicago", 850, 28.50, 26,   4.0, ( 3, (1, 2), 0.0, (2, 12))),
    ("M002", "Golden Dragon",        "Chinese", "Chicago", 620, 32.00, 18,   1.5, ( 5, (1, 3), 0.2, (4, 24))),
    ("M003", "Burrito Bros",         "Mexican", "Chicago", 940, 21.75, 31,   6.2, ( 2, (1, 2), 0.0, (2, 8))),
    ("M004", "Saigon Street",        "Vietnamese", "Evanston", 410, 26.00, 14,  -2.0, ( 6, (2, 3), 0.17, (6, 30))),
    ("M005", "Mama Rosa's",          "Pizza",   "Chicago", 380, 30.25, 9,  -18.5, (14, (2, 5), 0.36, (12, 60))),
    ("M006", "The Wok Shop",         "Chinese", "Oak Park", 150, 24.50, 4,  -32.0, (11, (3, 5), 0.45, (24, 96))),
    ("M007", "Casa Miguel",          "Mexican", "Chicago", 720, 23.00, 22,  -8.0, ( 9, (2, 4), 0.22, (8, 40))),
    ("M008", "Pho Real",             "Vietnamese", "Chicago", 530, 27.50, 16,   2.8, ( 4, (1, 3), 0.25, (4, 20))),
    ("M009", "Slice of Heaven",      "Pizza",   "Evanston", 95, 25.00, 3,  -41.0, (12, (3, 5), 0.5, (30, 120))),
    ("M010", "Dragon Palace",        "Chinese", "Chicago", 1100, 35.00, 38,  -12.4, (13, (2, 5), 0.31, (10, 48))),
    ("M011", "Taco Loco",            "Mexican", "Oak Park", 210, 19.50, 7,  -25.0, (10, (2, 5), 0.4, (18, 72))),
    ("M012", "Little Hanoi",         "Vietnamese", "Evanston", 340, 29.00, 12,   0.5, ( 3, (1, 2), 0.0, (3, 10))),
]


def main() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA_PATH.read_text())

    now = datetime.now()
    issue_rows = []
    issue_n = 0

    for (mid, name, cat, city, orders, aov, months, trend, profile) in MERCHANTS:
        conn.execute(
            "INSERT INTO merchants VALUES (?,?,?,?,?,?,?,?)",
            (mid, name, cat, city, orders, aov, months, trend),
        )
        n_issues, sev_range, pct_open, res_range = profile
        n_open = round(n_issues * pct_open)
        for i in range(n_issues):
            issue_n += 1
            reported = now - timedelta(days=random.uniform(1, min(months, 6) * 30))
            severity = random.randint(*sev_range)
            is_open = i < n_open
            if is_open:
                resolved_at, res_hours = None, None
            else:
                res_hours = round(random.uniform(*res_range), 1)
                resolved_at = (reported + timedelta(hours=res_hours)).isoformat(timespec="seconds")
            issue_rows.append((
                f"I{issue_n:04d}", mid, random.choice(ISSUE_TYPES), severity,
                reported.isoformat(timespec="seconds"), resolved_at, res_hours,
            ))

    conn.executemany("INSERT INTO issues VALUES (?,?,?,?,?,?,?)", issue_rows)
    conn.commit()

    n_m = conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0]
    n_i = conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0]
    conn.close()
    print(f"Created {DB_PATH} with {n_m} merchants and {n_i} issues.")


if __name__ == "__main__":
    main()
