#!/usr/bin/env python3
"""Run the daily batch: process up to N successful games from the queue.

Skips (mirror_verify_failed / skipped_unknown_family) do NOT consume the
daily quota. To avoid runaway skipping when an upstream provider is down
or a new family shows up, MAX_SKIPS_PER_RUN caps the total skip count and
bails out early.
"""
import sys
import time
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import DAILY_BATCH_SIZE
from db import get_pending_games, get_stats
from lib.pipeline import process_game, SkipWithWarning

MAX_SKIPS_PER_RUN = 20
FETCH_MULTIPLIER = 3  # oversample pending list because some may skip
SKIP_LOG_PATH = Path(__file__).resolve().parent / "data" / "skipped.tsv"


def _append_skip_log(slug: str, status: str, reason: str) -> None:
    SKIP_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not SKIP_LOG_PATH.exists():
        SKIP_LOG_PATH.write_text("timestamp	slug	status	reason\n")
    with SKIP_LOG_PATH.open("a") as f:
        f.write(f"{datetime.now().isoformat()}	{slug}	{status}	{reason}\n")


def main():
    batch_size = DAILY_BATCH_SIZE
    if len(sys.argv) > 1:
        batch_size = int(sys.argv[1])

    print("=== Daily Batch Run ===")
    print(f"Batch size (successes needed): {batch_size}")
    print(f"Max skips this run: {MAX_SKIPS_PER_RUN}")
    print(f"Time: {datetime.now().isoformat()}")
    print()

    # Pull an oversample of pending games so we can skip some without
    # falling short of the batch target.
    fetch_size = batch_size * FETCH_MULTIPLIER
    pending = get_pending_games(fetch_size)
    if not pending:
        print("No pending games in the queue. All done!")
        _print_summary()
        return

    print(f"Fetched {len(pending)} pending candidates; aiming for {batch_size} successes.\n")

    success_count = 0
    fail_count = 0
    skip_count = 0
    seen = 0

    for game in pending:
        if success_count >= batch_size:
            break
        if skip_count >= MAX_SKIPS_PER_RUN:
            print(f"\n!!! Skip cap ({MAX_SKIPS_PER_RUN}) reached; halting early.")
            break

        seen += 1
        game_dict = dict(game)
        print(f"[{seen}] {game_dict['title']} ({game_dict['slug']})")

        ok, error = process_game(game_dict)
        if ok is True:
            success_count += 1
        elif ok is False:
            fail_count += 1
        else:
            # SkipWithWarning: does not count against the daily target.
            skip_count += 1
            skip = error  # SkipWithWarning instance
            _append_skip_log(game_dict["slug"], getattr(skip, "status", "skipped"),
                             getattr(skip, "reason", str(skip)))

        if success_count < batch_size and skip_count < MAX_SKIPS_PER_RUN:
            time.sleep(2)

    print(f"\n=== Batch Complete ===")
    print(f"Success: {success_count}")
    print(f"Failed:  {fail_count}")
    print(f"Skipped: {skip_count} (see {SKIP_LOG_PATH})")
    if success_count < batch_size:
        print(f"WARNING: reached target of {success_count}/{batch_size} successes only.")
    print()
    _print_summary()


def _print_summary():
    stats = get_stats()
    o = stats["overall"]
    t = stats["today"]
    print("--- Overall ---")
    print(f"  Total: {o.get('total', 0)}")
    print(f"  Done:  {o.get('done', 0)}")
    print(f"  Pending: {o.get('pending', 0)}")
    print(f"  Failed: {o.get('failed', 0)}")
    print(f"  Skipped: {o.get('skipped', 0)}")
    print(f"  In Progress: {o.get('in_progress', 0)}")
    print(f"--- Today ({datetime.now().strftime('%Y-%m-%d')}) ---")
    print(f"  Processed: {t.get('total', 0)}")
    print(f"  Success: {t.get('success', 0)}")
    print(f"  Failed: {t.get('failed', 0)}")
    print(f"  Skipped: {t.get('skipped', 0)}")


if __name__ == "__main__":
    main()
