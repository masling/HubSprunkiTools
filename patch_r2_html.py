#!/usr/bin/env python3
"""Patch published game entry HTML directly in R2 without re-downloading games."""
import argparse
import gzip
import json
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from config import R2_GAME_BUCKET, SPUNKIX_STATIC_DIR, SUPABASE_KEY, SUPABASE_URL, SSL_CTX
from db import get_conn
from lib.html_processor import process_game_html
from lib.pipeline import ensure_game_shared_assets
from lib.r2_client import _game_client

ENTRY_CACHE_CONTROL = "public, max-age=86400, stale-while-revalidate=604800"


def published_games(slug=None, start_after=None):
    conn = get_conn()
    try:
        if slug:
            return conn.execute(
                "SELECT slug, title FROM games_queue WHERE slug = ? AND status = 'done'",
                (slug,),
            ).fetchall()
        if start_after:
            return conn.execute(
                "SELECT slug, title FROM games_queue "
                "WHERE status = 'done' AND slug > ? ORDER BY slug",
                (start_after,),
            ).fetchall()
        return conn.execute("SELECT slug, title FROM games_queue WHERE status = 'done' ORDER BY slug").fetchall()
    finally:
        conn.close()


def published_non_puzzle_games(exclude_queue=False):
    request = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/games"
        "?select=slug,title,embed_url,player_layout"
        "&is_published=eq.true&player_layout=neq.puzzle&limit=1000",
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"},
    )
    with urllib.request.urlopen(request, timeout=30, context=SSL_CTX) as response:
        games = json.loads(response.read())

    excluded = set()
    if exclude_queue:
        excluded = {row["slug"] for row in published_games()}
    local_root = SPUNKIX_STATIC_DIR / "game"
    rows_by_slug = {}
    for game in games:
        path_parts = Path(urlsplit(game.get("embed_url") or "").path).parts
        if len(path_parts) < 3 or path_parts[-1] != "index.html":
            continue
        r2_slug = path_parts[-2]
        if r2_slug in excluded or not (local_root / r2_slug / "index.html").is_file():
            continue
        rows_by_slug.setdefault(r2_slug, {"slug": r2_slug, "title": game["title"]})
    return sorted(rows_by_slug.values(), key=lambda row: row["slug"])


def patch_game(client, slug, title, dry_run=False):
    key = f"game/{slug}/index.html"
    response = client.get_object(Bucket=R2_GAME_BUCKET, Key=key)
    body = response["Body"].read()
    if response.get("ContentEncoding") == "gzip":
        body = gzip.decompress(body)

    with tempfile.TemporaryDirectory(prefix="sprunkix-r2-html-") as temp_dir:
        html_path = Path(temp_dir) / "index.html"
        html_path.write_bytes(body)
        changes = process_game_html(html_path, slug, title)
        processed = html_path.read_bytes()

    if not changes:
        return "unchanged"
    if dry_run:
        return ", ".join(changes)

    compressed = gzip.compress(processed, compresslevel=9)
    client.put_object(
        Bucket=R2_GAME_BUCKET,
        Key=key,
        Body=compressed,
        ContentType="text/html",
        ContentEncoding="gzip",
        CacheControl=ENTRY_CACHE_CONTROL,
        ACL="public-read",
    )
    return ", ".join(changes)


def patch_local_game(slug, title, dry_run=False):
    html_path = SPUNKIX_STATIC_DIR / "game" / slug / "index.html"
    if not html_path.is_file():
        return "missing locally"
    if dry_run:
        with tempfile.TemporaryDirectory(prefix="sprunkix-local-html-") as temp_dir:
            copy = Path(temp_dir) / "index.html"
            copy.write_bytes(html_path.read_bytes())
            changes = process_game_html(copy, slug, title)
    else:
        changes = process_game_html(html_path, slug, title)
    return ", ".join(changes) if changes else "unchanged"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("slug", nargs="?", help="Patch only one published game")
    parser.add_argument("--all", action="store_true", help="Patch every published game")
    parser.add_argument("--dry-run", action="store_true", help="Inspect without uploading")
    parser.add_argument("--start-after", help="Resume the all-games run after this slug")
    parser.add_argument(
        "--published-sprunki",
        action="store_true",
        help="Patch locally available published non-puzzle games from the main site",
    )
    parser.add_argument(
        "--exclude-queue",
        action="store_true",
        help="Skip games already tracked as done in the daily queue",
    )
    parser.add_argument("--local-only", action="store_true", help="Patch local entry HTML without reading R2")
    args = parser.parse_args()
    if not args.slug and not args.all and not args.published_sprunki:
        parser.error("provide a slug, --all, or --published-sprunki")

    rows = (
        published_non_puzzle_games(args.exclude_queue)
        if args.published_sprunki
        else published_games(args.slug, args.start_after)
    )
    if not rows:
        raise SystemExit("No matching published games")
    if not args.dry_run and not args.local_only:
        ensure_game_shared_assets()

    client = None if args.local_only else _game_client()
    updated = unchanged = failed = 0
    for row in rows:
        try:
            result = (
                patch_local_game(row["slug"], row["title"], args.dry_run)
                if args.local_only
                else patch_game(client, row["slug"], row["title"], args.dry_run)
            )
            print(f"[{row['slug']}] {result}")
            if result == "unchanged":
                unchanged += 1
            else:
                updated += 1
        except Exception as error:
            print(f"[{row['slug']}] FAILED: {error}")
            failed += 1
    print(f"Updated: {updated}, unchanged: {unchanged}, failed: {failed}")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
