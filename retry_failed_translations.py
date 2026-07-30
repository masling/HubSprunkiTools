#!/usr/bin/env python3
"""Retry only translation-stage failures without rebuilding published games."""
from datetime import datetime

from config import TARGET_LOCALES
from db import get_conn, log_batch, update_game_status
from lib.indexnow import build_game_urls, submit_urls
from lib.seo_translate import trigger_translation


def failed_translation_games():
    conn = get_conn()
    try:
        return conn.execute(
            "SELECT slug, game_id FROM games_queue "
            "WHERE status = 'failed' AND game_id IS NOT NULL "
            "AND error LIKE 'Translation failed:%' ORDER BY updated_at"
        ).fetchall()
    finally:
        conn.close()


def main():
    rows = failed_translation_games()
    if not rows:
        print("No translation-stage failures to retry.")
        return
    today = datetime.now().strftime("%Y-%m-%d")
    succeeded = failed = 0
    for index, row in enumerate(rows, 1):
        slug, game_id = row["slug"], row["game_id"]
        print(f"[{index}/{len(rows)}] {slug}")
        update_game_status(slug, "translating")
        success, output = trigger_translation(game_id, TARGET_LOCALES)
        if not success:
            error = f"Translation failed: {output[-2000:]}"
            update_game_status(slug, "failed", error=error)
            log_batch(today, slug, "failed", error=error)
            print(f"  FAILED: {error[:500]}")
            failed += 1
            continue
        update_game_status(slug, "indexing")
        _, message = submit_urls(build_game_urls(slug, ["en"] + TARGET_LOCALES))
        update_game_status(slug, "done")
        log_batch(today, slug, "done")
        print(f"  DONE · IndexNow: {message}")
        succeeded += 1
    print(f"Succeeded: {succeeded}, failed: {failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
