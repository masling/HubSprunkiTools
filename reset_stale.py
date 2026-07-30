#!/usr/bin/env python3
"""Reset queue rows that got stuck in an intermediate status.

Any row whose status is not one of the recognised terminal states
(pending / done / published / exists / failed / skipped_* /
mirror_verify_failed) is treated as "left over from an interrupted
run" and moved back to pending so run_daily.py or run_one.py can
retry it cleanly.

Usage:
    python3 reset_stale.py            # reset everything stuck
    python3 reset_stale.py --dry-run  # just report what would change
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from db import get_conn

TERMINAL = (
    "pending", "done", "published", "exists", "failed",
    "skipped_unknown_family", "skipped_iframe_embed",
    "mirror_verify_failed",
)


def main():
    dry_run = "--dry-run" in sys.argv[1:]
    placeholders = ",".join(["?"] * len(TERMINAL))
    conn = get_conn()
    rows = conn.execute(
        f"SELECT slug, status, updated_at FROM games_queue "
        f"WHERE status NOT IN ({placeholders}) ORDER BY updated_at",
        TERMINAL,
    ).fetchall()

    if not rows:
        print("Nothing to reset. Queue is clean.")
        return

    print(f"Stuck rows ({len(rows)}):")
    for r in rows:
        print(f"  {r['status']:22s}  {r['updated_at']}  {r['slug']}")

    if dry_run:
        print("\n(dry-run) not modifying the queue")
        return

    conn.execute(
        f"UPDATE games_queue SET status='pending', error=NULL "
        f"WHERE status NOT IN ({placeholders})",
        TERMINAL,
    )
    conn.commit()
    print(f"\nReset {conn.total_changes} row(s) to pending.")


if __name__ == "__main__":
    main()
