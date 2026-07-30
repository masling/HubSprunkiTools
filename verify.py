#!/usr/bin/env python3
"""Verify all configuration and connections before running the pipeline."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config
from config import validate

def main():
    print("=== Configuration Verification ===\n")

    errors = validate()
    if errors:
        print("ERRORS:")
        for e in errors:
            print(f"  - {e}")
    else:
        print("[OK] All required credentials found")

    # Paths
    print(f"\n[{'OK' if config.SPUNKIX_STATIC_DIR.exists() else 'FAIL'}] Static dir")
    print(f"[{'OK' if config.HUBSPRUNKI_DIR.exists() else 'FAIL'}] HubSprunki dir")
    print(f"[{'OK' if config.EXCEL_PATH.exists() else 'FAIL'}] Excel file")
    seo_script = config.HUBSPRUNKI_DIR / "scripts" / "seo-translate.mjs"
    print(f"[{'OK' if seo_script.exists() else 'FAIL'}] SEO translate script")

    # DB
    from db import get_conn, count_by_status
    conn = get_conn()
    counts = count_by_status()
    total = sum(counts.values())
    print(f"\n[OK] Database: {total} games")
    for status, count in sorted(counts.items()):
        print(f"     {status}: {count}")
    conn.close()

    # Supabase
    print("\n--- Supabase ---")
    try:
        from lib.supabase_client import _request
        data = _request("GET", "categories?select=id,name&limit=3")
        print(f"[OK] Found {len(data)} categories")
    except Exception as e:
        print(f"[FAIL] {e}")

    # R2 game bucket
    print("\n--- R2 Game Bucket ---")
    try:
        import boto3
        s3 = boto3.client("s3",
            endpoint_url=f"https://{config.R2_IMG_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=config.R2_GAME_ACCESS_KEY,
            aws_secret_access_key=config.R2_GAME_SECRET_KEY,
            region_name="auto")
        s3.head_bucket(Bucket=config.R2_GAME_BUCKET)
        print(f"[OK] Bucket '{config.R2_GAME_BUCKET}' accessible")
    except Exception as e:
        err = str(e)
        if "NoSuchBucket" in err:
            print(f"[FAIL] Bucket '{config.R2_GAME_BUCKET}' does not exist!")
            print(f"       Set R2_GAME_BUCKET in .env")
        elif "AccessDenied" in err:
            print(f"[WARN] Bucket access denied (might exist)")
        else:
            print(f"[FAIL] {err[:100]}")

    # LLM
    print("\n--- LLM (Content Optimization) ---")
    try:
        from lib.content_optimizer import optimize_content
        result = optimize_content({
            "title": "Test Game",
            "description": "A fun test game.",
            "howto": "Click to play.",
        })
        print(f"[OK] LLM responded: meta_title='{result.get('meta_title','')[:40]}'")
    except Exception as e:
        print(f"[FAIL] {e}")

    # CDN
    print("\n--- CDN ---")
    try:
        import urllib.request
        url = f"{config.GAME_CDN_URL}/game/sprunki-deluxe/index.html"
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[OK] CDN accessible ({resp.status})")
    except Exception as e:
        print(f"[FAIL] {e}")

    # IndexNow
    print("\n--- IndexNow ---")
    try:
        import urllib.request
        url = f"{config.SITE_URL}/{config.INDEXNOW_API_KEY}.txt"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[OK] Key file accessible")
    except Exception as e:
        print(f"[WARN] {e}")

    print("\n=== Verification Complete ===")

if __name__ == "__main__":
    main()
