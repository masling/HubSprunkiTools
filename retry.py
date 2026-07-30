#!/usr/bin/env python3
"""Retry failed games or force re-process existing ones.

Usage:
  python3 retry.py                        # List failed games
  python3 retry.py --reset                # Reset all failed back to pending
  python3 retry.py --run                  # Reset and process all failed games now
  python3 retry.py <slug>                 # Reset and run a specific game
  python3 retry.py <slug> --force         # Force re-download and re-upload
  python3 retry.py --run --force          # Force re-process all failed games
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from db import get_conn, update_game_status, count_by_status, get_game_by_slug
from lib.pipeline import process_game

def main():
    conn = get_conn()
    failed = conn.execute(
        "SELECT slug, title, error, updated_at FROM games_queue WHERE status = 'failed' ORDER BY updated_at DESC"
    ).fetchall()
    conn.close()

    args = sys.argv[1:]
    force = "--force" in args
    args = [a for a in args if a != "--force"]

    if not failed and not args:
        print("No failed games to retry.")
        return

    if args and not args[0].startswith("--"):
        slug = args[0]
        print(f"{'Force ' if force else ''}Running: {slug}")
        update_game_status(slug, "pending", error=None)
        game = get_game_by_slug(slug)
        if game:
            process_game(dict(game), force=force)
        return

    mode = args[0] if args else ""

    if not failed:
        print("No failed games to retry.")
        return

    print(f"Failed games ({len(failed)}):\n")
    for r in failed:
        err = (r["error"] or "")[:80]
        print(f"  {r['slug']:45s} {r['updated_at']}")
        if err:
            print(f"  {'':45s} {err}")
    print()

    if mode == "--reset":
        for r in failed:
            update_game_status(r["slug"], "pending", error=None)
        print(f"Reset {len(failed)} games to pending.")

    elif mode == "--run":
        print(f"{'Force ' if force else ''}Retrying {len(failed)} failed games...\n")
        success = 0
        for r in failed:
            slug = r["slug"]
            game = get_game_by_slug(slug)
            if not game:
                continue
            update_game_status(slug, "pending", error=None)
            print(f"[{slug}]")
            ok, _ = process_game(dict(game), force=force)
            if ok:
                success += 1
            print()
        print(f"Retry complete: {success}/{len(failed)} succeeded")

    else:
        print("Use --reset to put back in queue, --run to retry now, --force to re-download")

if __name__ == "__main__":
    main()
