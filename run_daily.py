#!/usr/bin/env python3
"""Run the daily batch: process N games from the queue."""
import sys
import time
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import DAILY_BATCH_SIZE
from db import get_pending_games, update_game_status, get_stats
from lib.pipeline import process_game

def main():
    batch_size = DAILY_BATCH_SIZE
    if len(sys.argv) > 1:
        batch_size = int(sys.argv[1])

    print(f"=== Daily Batch Run ===")
    print(f"Batch size: {batch_size}")
    print(f"Time: {datetime.now().isoformat()}")
    print()

    # Get pending games
    pending = get_pending_games(batch_size)
    if not pending:
        print("No pending games in the queue. All done!")
        _print_summary()
        return

    print(f"Processing {len(pending)} games...\n")

    success_count = 0
    fail_count = 0

    for i, game in enumerate(pending, 1):
        game_dict = dict(game)
        print(f"[{i}/{len(pending)}] {game_dict['title']} ({game_dict['slug']})")

        ok, error = process_game(game_dict)
        if ok:
            success_count += 1
        else:
            fail_count += 1

        # Brief pause between games to avoid rate limits
        if i < len(pending):
            time.sleep(2)

    print(f"\n=== Batch Complete ===")
    print(f"Success: {success_count}")
    print(f"Failed:  {fail_count}")
    print()
    _print_summary()

def _print_summary():
    stats = get_stats()
    o = stats["overall"]
    t = stats["today"]
    print(f"--- Overall ---")
    print(f"  Total: {o.get('total', 0)}")
    print(f"  Done:  {o.get('done', 0)}")
    print(f"  Pending: {o.get('pending', 0)}")
    print(f"  Failed: {o.get('failed', 0)}")
    print(f"  In Progress: {o.get('in_progress', 0)}")
    print(f"--- Today ({datetime.now().strftime('%Y-%m-%d')}) ---")
    print(f"  Processed: {t.get('total', 0)}")
    print(f"  Success: {t.get('success', 0)}")
    print(f"  Failed: {t.get('failed', 0)}")

if __name__ == "__main__":
    main()
