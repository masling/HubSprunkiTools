#!/usr/bin/env python3
"""Rebuild already-published games from their original source URL.

Usage:
  python3 fix_html.py              # Fix all done games
  python3 fix_html.py <slug>       # Fix specific game
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import SPUNKIX_STATIC_DIR
from db import get_conn, update_game_status
from lib.downloader import download_game
from lib.html_processor import process_game_html
from lib.pipeline import _verify_uploaded_game, ensure_game_shared_assets
from lib.r2_client import upload_game_directory

def main():
    conn = get_conn()
    
    if len(sys.argv) > 1:
        slug = sys.argv[1]
        rows = conn.execute(
            "SELECT slug, title, payurl FROM games_queue WHERE slug = ?", (slug,)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT slug, title, payurl FROM games_queue "
            "WHERE status = 'done' ORDER BY updated_at DESC"
        ).fetchall()
    conn.close()

    fixed = 0
    skipped = 0
    if rows:
        ensure_game_shared_assets()
    for r in rows:
        slug = r["slug"]
        title = r["title"]
        local_index = SPUNKIX_STATIC_DIR / "game" / slug / "index.html"
        game_dir = SPUNKIX_STATIC_DIR / "game" / slug

        try:
            update_game_status(slug, "downloading")
            print(f"  [{slug}] Re-downloading original HTML...")
            download_game(r["payurl"], slug, skip_if_exists=False)

            changes = process_game_html(local_index, slug, title)
            print(f"  [{slug}] HTML: {', '.join(changes) if changes else 'validated'}")

            update_game_status(slug, "uploading_cdn")
            embed_url = upload_game_directory(game_dir, slug)
            uploaded_hash = _verify_uploaded_game(embed_url, local_index)
            update_game_status(slug, "done", embed_url=embed_url)
            print(f"  [{slug}] Uploaded and verified: sha256={uploaded_hash[:16]}")
            fixed += 1
        except Exception as e:
            update_game_status(slug, "failed", error=str(e))
            print(f"  [{slug}] Rebuild FAILED: {e}")
            skipped += 1

    print(f"\nFixed: {fixed}, Skipped: {skipped}")

if __name__ == "__main__":
    main()
