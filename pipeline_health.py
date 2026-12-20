"""Read-only aggregate checks for the Oracle pipeline. Never print credentials."""
import os
import subprocess
from contextlib import closing

import requests

from database import get_db_connection


CHECKS = {
    "inventory": """
        SELECT count(*) AS items, max(fetched_at) AS last_fetch,
               count(*) FILTER (WHERE asset_type_id=92) AS backgrounds,
               max(fetched_at) FILTER (WHERE asset_type_id=92) AS last_background,
               count(*) FILTER (WHERE created_at IS NULL) AS missing_dates
        FROM items""",
    "queue": """
        SELECT count(*) AS discovered,
               count(*) FILTER (WHERE i.id IS NULL) AS outstanding,
               count(*) FILTER (WHERE i.id IS NULL AND f.attempts >= 3
                   AND f.reason='not found (batch)'
                   AND f.last_tried > now() - interval '7 days') AS temporarily_excluded
        FROM discovered_items d LEFT JOIN items i ON i.id=d.id
        LEFT JOIN failed_items f ON f.id=d.id""",
    "snapshots": "SELECT max(snapshot_at) AS latest FROM item_history",
    "sales": "SELECT max(sale_time) AS latest_recorded_sale FROM my_sales",
    "clock": "SELECT now() AS db_now",
}


def report():
    for service in ("ugc-bot", "ugc-enrich"):
        try:
            result = subprocess.run(["systemctl", "is-active", service],
                                    capture_output=True, text=True, timeout=4)
            print(f"[health] {service}={result.stdout.strip() or 'unknown'}")
        except (OSError, subprocess.TimeoutExpired):
            print(f"[health] {service}=unknown")
    try:
        port = int(os.getenv("PORT", "10000"))
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(f"http://127.0.0.1:{port}/", timeout=4,
                                   allow_redirects=False)
            ready = response.status_code == 200 and response.text.strip() == "OK"
            print(f"[health] discord_ready={ready} http={response.status_code}")
    except (ValueError, requests.RequestException):
        print("[health] discord_ready=unknown")

    with closing(get_db_connection()) as conn:
        conn.set_session(readonly=True)
        for name, sql in CHECKS.items():
            try:
                with conn, conn.cursor() as cur:
                    cur.execute("SET LOCAL statement_timeout = '12s'")
                    cur.execute("SET LOCAL TIME ZONE 'UTC'")
                    cur.execute(sql)
                    values = dict(zip((c.name for c in cur.description), cur.fetchone()))
                    print(f"[health] {name} " + " ".join(
                        f"{key}={value}" for key, value in values.items()))
            except Exception as exc:
                print(f"[health] {name}=unavailable ({type(exc).__name__})")


if __name__ == "__main__":
    try:
        report()
    except Exception as exc:
        print(f"[health] database=unavailable ({type(exc).__name__})")
