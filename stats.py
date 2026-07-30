#!/usr/bin/env python3
"""Show task statistics and recent activity."""
import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))

from db import get_stats, get_recent_activity, count_by_status

def main():
    stats = get_stats()
    o = stats["overall"]
    t = stats["today"]
    today_str = datetime.now().strftime("%Y-%m-%d")

    print("=" * 60)
    print("  Game Publishing Task System - Statistics")
    print("=" * 60)

    print("\n--- Overall ---")
    total = o.get("total", 0) or 0
    done = o.get("done", 0) or 0
    pending = o.get("pending", 0) or 0
    published = o.get("published", 0) or 0
    exists_local = o.get("exists_local", 0) or 0
    failed = o.get("failed", 0) or 0
    in_progress = o.get("in_progress", 0) or 0
    pct = f"{done/total*100:.1f}%" if total else "0%"
    print(f"  Total games:       {total}")
    print(f"  Completed:         {done} ({pct})")
    print(f"  Already published: {published}")
    print(f"  Local exists:      {exists_local}")
    print(f"  Pending:           {pending}")
    print(f"  Failed:            {failed}")
    print(f"  In Progress:       {in_progress}")
    print(f"  Remaining (todo):  {pending}")

    print(f"\n--- Today ({today_str}) ---")
    print(f"  Processed:   {t.get('total', 0) or 0}")
    print(f"  Success:     {t.get('success', 0) or 0}")
    print(f"  Failed:      {t.get('failed', 0) or 0}")
    print(f"  In Progress: {t.get('in_progress', 0) or 0}")

    print("\n--- Status Breakdown ---")
    for status, count in count_by_status().items():
        bar = "#" * min(count, 40)
        print(f"  {status:20s} {count:5d}  {bar}")

    print("\n--- Daily History (last 14 days) ---")
    daily = stats["daily"]
    if daily:
        for d in daily:
            dt = d["batch_date"]
            total_d = d["total"] or 0
            success_d = d["success"] or 0
            failed_d = d["failed"] or 0
            marker = " <-- today" if dt == today_str else ""
            print(f"  {dt}  total={total_d:3d}  ok={success_d:3d}  fail={failed_d:3d}{marker}")
    else:
        print("  (no batches run yet)")

    print("\n--- Recent Activity (last 20) ---")
    recent = get_recent_activity(20)
    if recent:
        for r in recent:
            status_icon = {"done": "[OK]", "failed": "[FAIL]", "error": "[ERR]"}.get(
                r["status"], f"[{r['status'][:4].upper()}]")
            err = f" - {r['error'][:60]}" if r.get("error") else ""
            print(f"  {status_icon} {r['slug']:40s} {r.get('batch_date', '')}{err}")
    else:
        print("  (no activity yet)")

    print("\n" + "=" * 60)

if __name__ == "__main__":
    main()
