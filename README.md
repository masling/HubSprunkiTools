# SprunkiX Game Publishing Task System

Automated pipeline for importing, publishing, translating, and indexing Sprunki games.
Processes 10 games per day from the source Excel file.

## Pipeline Stages

1. **Download** - Fetch game HTML from `payurl` (skipped if already on CDN)
2. **Process HTML** - Modify the downloaded HTML:
   - Set `<title>` to game title
   - Set `<link rel="canonical">` to `https://sprunkix.com/game/{slug}`
   - Add `<h1 class="loading-text">` for loading state
   - Add `<script src="/a.js?v=20260715a">` for attribution
   - Preserve all original inline and external game scripts
3. **Upload CDN** - Upload processed HTML to R2 and verify the uploaded bytes
4. **Thumbnail** - Download thumbnail, upload to R2 (img.sprunkix.com)
5. **LLM Optimize** - Rewrite game content using Volcengine Ark (deepseek-v4-flash)
6. **Create Game** - Insert optimized game record into Supabase
7. **Translate** - Trigger SEO translation for de/fr/es/it/ja via HubSprunki script
8. **IndexNow** - Submit all locale URLs to IndexNow (Bing + IndexNow API)

## Excel Format

870 games total. Rows with **red font** = already published (26), marked as
`published` status and excluded from processing. 844 remain `pending`.

## Quick Start

```bash
cd /path/to/sprunx/tools
pip3 install -r requirements.txt

python3 import_games.py      # Import from Excel (detects red font)
python3 verify.py            # Check all connections
python3 stats.py             # View statistics
python3 run_daily.py         # Run daily batch (10 games)
python3 run_one.py <slug>    # Process single game (testing)
python3 run_one.py <slug> --force  # Force a fresh download and CDN rebuild
python3 fix_html.py <slug>   # Re-download, rebuild, upload, and verify one game
python3 patch_r2_html.py <slug>  # Patch one R2 entry HTML without downloading the source game
python3 patch_r2_html.py --all   # Patch all published R2 entry HTML files
python3 patch_r2_html.py --published-sprunki --exclude-queue  # Patch older local non-puzzle games
python3 retry_failed_translations.py  # Retry only translation-stage failures
```

## Configuration

Credentials auto-loaded from existing project files:
- **Supabase**: from `HubSprunki/.env.local`
- **R2 game CDN**: from `sprunkiX/r2.txt`
- **R2 image bucket**: from Supabase `site_settings` at runtime
- **LLM (Ark)**: from `HubSprunki/.env.local` (`ARK_API_KEY`)
- **IndexNow**: from `HubSprunki/.env.local`

## Daily Automation

```bash
0 9 * * * cd /path/to/sprunx/tools && python3 run_daily.py >> data/cron.log 2>&1
```

## HTML Processing

Each downloaded game HTML is modified before CDN upload:
- Title, canonical URL, loading-text H1, attribution script, and result-sharing bridge added
- Original scripts are preserved byte-for-byte
- Attribution is inserted before the real final `</body>` element, never inside
  TurboWarp's inline JavaScript
- Uploaded HTML must match the local SHA-256 hash before a task can finish
- `assets/result-bridge.js` is uploaded to the game CDN root before game HTML is checked or published
- Existing published games need a one-time `python3 fix_html.py <slug>` rebuild to receive the bridge

## LLM Content Optimization

Game descriptions are rewritten by deepseek-v4-flash before publishing:
- Original, SEO-friendly markdown with structured sections
- Optimized meta_title (60 chars) and meta_description (160 chars)
- Falls back to original Excel content if LLM fails

## File Structure

```
sprunx/tools/
├── config.py              # Auto-loads creds from existing files
├── db.py                  # SQLite task queue
├── verify.py              # Connection testing
├── import_games.py        # Import from Excel (detects red font)
├── run_daily.py           # Daily batch (10 games)
├── run_one.py             # Single game (testing)
├── stats.py               # Statistics dashboard
├── lib/
│   ├── excel_reader.py    # Parse Excel, detect red font
│   ├── html_processor.py  # Modify game HTML (title, canonical, scripts)
│   ├── content_optimizer.py # LLM content rewriting
│   ├── downloader.py      # Download game HTML and thumbnails
│   ├── r2_client.py       # Upload to Cloudflare R2
│   ├── supabase_client.py # Supabase REST API
│   ├── seo_translate.py   # Trigger HubSprunki translation
│   ├── indexnow.py        # Submit URLs to IndexNow
│   └── pipeline.py        # 8-stage orchestrator
└── data/tasks.db          # SQLite database (auto-created)
```
