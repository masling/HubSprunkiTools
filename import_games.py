#!/usr/bin/env python3
"""Import games from the Excel file into the task queue.

- Red font rows = already published (26 games) -> status 'published'
- Games with existing local files in static/game/ -> status 'exists'
- Both are excluded from daily processing
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import EXCEL_PATH, SPUNKIX_STATIC_DIR
from db import get_conn, count_by_status
from lib.excel_reader import read_games

def main():
    print(f"Reading Excel: {EXCEL_PATH}")
    if not EXCEL_PATH.exists():
        print(f"ERROR: Excel file not found: {EXCEL_PATH}")
        sys.exit(1)

    games = read_games(EXCEL_PATH)
    print(f"Found {len(games)} games with payurl")

    # Check which games already exist locally
    game_dir = SPUNKIX_STATIC_DIR / "game"
    local_slugs = set()
    if game_dir.exists():
        for d in game_dir.iterdir():
            if d.is_dir() and (d / "index.html").exists():
                local_slugs.add(d.name)

    imported = 0
    published = 0
    exists_local = 0
    skipped = 0
    conn = get_conn()

    for g in games:
        if not g["slug"]:
            print(f"  SKIP (no slug): row {g['row_number']} - {g['title']}")
            skipped += 1
            continue

        # Upsert game data
        conn.execute("""
            INSERT INTO games_queue (row_number, title, title_link, thumbnail_url, slug,
                description, howto, features, why, extdesc, tags, payurl)
            VALUES (:row_number, :title, :title_link, :thumbnail_url, :slug,
                :description, :howto, :features, :why, :extdesc, :tags, :payurl)
            ON CONFLICT(slug) DO UPDATE SET
                title=excluded.title, payurl=excluded.payurl,
                thumbnail_url=excluded.thumbnail_url,
                description=excluded.description,
                howto=excluded.howto, features=excluded.features,
                why=excluded.why, extdesc=excluded.extdesc,
                updated_at=datetime('now')
        """, g)

        # Determine status: published (red) > exists (local file) > pending
        if g.get("is_published"):
            conn.execute(
                "UPDATE games_queue SET status = 'published' WHERE slug = ? AND status = 'pending'",
                (g["slug"],)
            )
            published += 1
        elif g["slug"] in local_slugs:
            conn.execute(
                "UPDATE games_queue SET status = 'exists' WHERE slug = ? AND status = 'pending'",
                (g["slug"],)
            )
            exists_local += 1
        imported += 1

    conn.commit()
    conn.close()

    print(f"\nImport complete:")
    print(f"  Total imported:  {imported}")
    print(f"  Published (red): {published}")
    print(f"  Local exists:    {exists_local}")
    print(f"  Skipped:         {skipped}")
    print(f"\nCurrent queue status:")
    for status, count in count_by_status().items():
        print(f"  {status}: {count}")

if __name__ == "__main__":
    main()
