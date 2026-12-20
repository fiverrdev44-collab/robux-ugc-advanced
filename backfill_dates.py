"""
backfill_dates.py — Fill missing created_at dates using the economy details endpoint.
Run from GitHub Actions. Processes in batches.
"""
import os
from collections import Counter
import time
import requests
from datetime import datetime
from database import get_db_connection
from safe_roblox import get as safe_get, shared_circuit_open


def log(msg):
    print(msg, flush=True)


DETAILS_URL = "https://economy.roblox.com/v2/assets/{}/details"


def fetch_created_date(asset_id, session, failures=None):
    """Get the creation date via the shared catalog-details transport."""
    try:
        r = safe_get(
            "catalog_details", DETAILS_URL.format(asset_id),
            session=session, timeout=10)
        if r.status_code != 200:
            if failures is not None:
                failures[f"http_{r.status_code}"] += 1
            return None
        data = r.json() or {}
        created_str = data.get("Created")
        if not created_str:
            if failures is not None:
                failures["missing_date"] += 1
            return None
        # Strip milliseconds + Z for psycopg2
        created_str = str(created_str)
        created_str = created_str.replace("Z", "").split(".")[0]
        return datetime.fromisoformat(created_str)
    except Exception as exc:
        if failures is not None:
            failures[type(exc).__name__] += 1
        return None


def backfill(batch_size=2000):
    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id FROM items
        WHERE created_at IS NULL
        ORDER BY favorite_count DESC
        LIMIT %s
    """, (batch_size,))
    ids = [r[0] for r in cur.fetchall()]

    if not ids:
        log("✅ No items need backfilling. All done.")
        cur.close(); conn.close()
        return

    log(f"📅 Backfilling {len(ids)} items (popularity-sorted)")

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json",
    })

    conn.commit()
    failures = Counter()
    filled = 0
    failed = 0
    start = time.time()

    for i, asset_id in enumerate(ids, 1):
        if shared_circuit_open("catalog_details"):
            log("⏸️ Shared Roblox circuit open — stopping backfill early.")
            break
        created = fetch_created_date(asset_id, session, failures)
        if created:
            try:
                cur.execute(
                    "UPDATE items SET created_at = %s WHERE id = %s AND created_at IS NULL",
                    (created, asset_id)
                )
                conn.commit()
                filled += cur.rowcount
            except Exception as e:
                failures["database"] += 1
                log(f"  DB update failed: {type(e).__name__}")
                try:
                    conn.rollback()
                except Exception:
                    pass
                failed += 1
        else:
            failed += 1

        if i % 50 == 0:
            elapsed = time.time() - start
            rate = i / elapsed if elapsed > 0 else 0
            log(f"  [{i}/{len(ids)}] filled={filled} failed={failed} ({rate:.1f}/s)")

    cur.close()
    conn.close()
    session.close()
    status = "PARTIAL" if failed or filled < len(ids) else "COMPLETE"
    log(f"[backfill] {status}: selected={len(ids)} filled={filled} failed={failed} "
        f"reasons={dict(failures)} elapsed={time.time()-start:.1f}s")
    if failures["database"] or (failed == len(ids) and not filled):
        raise RuntimeError("Backfill failed; see aggregate reasons above")


if __name__ == "__main__":
    import os
    batch = int(os.getenv("BATCH_SIZE", "3000"))
    backfill(batch)
