"""Full pipeline orchestrator for processing a single game."""
import gzip
import hashlib
import re
import sys
import time
import tempfile
import urllib.request
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    GAME_CDN_URL, SITE_URL, TARGET_LOCALES, DEFAULT_CATEGORY,
    SPUNKIX_STATIC_DIR, SSL_CTX,
    IFRAME_EMBED_ENABLED, GD_SITE_ID,
)
from db import update_game_status, log_batch
from lib.downloader import download_game, download_thumbnail
from lib.html_processor import process_game_html, validate_game_html
from lib.r2_client import upload_game_directory, upload_game_shared_asset, upload_thumbnail
from lib.game_family import detect as detect_game_family, is_mirror_family, is_iframe_embed_family, is_turbowarp_family
from lib.mirror_downloader import mirror_game, verify_uploaded_mirror, MirrorError
from lib.supabase_client import create_game, game_exists, get_game_id, add_tags
from lib.content_optimizer import optimize_content
from lib.seo_translate import trigger_translation
from lib.indexnow import submit_urls, build_game_urls
from lib.excel_reader import compose_description

_CLOUDFLARE_BEACON_SCRIPT_RE = re.compile(
    br'(?:\r?\n[ \t]*)?<script\b'
    br'(?=[^>]*\bsrc=["\']https://static\.cloudflareinsights\.com/'
    br'beacon(?:\.min)?\.js/[^"\']*["\'])'
    br'(?=[^>]*\bdata-cf-beacon=)[^>]*>\s*</script>',
    re.IGNORECASE,
)
_SHARED_ASSETS_READY = False


def ensure_game_shared_assets():
    """Upload shared game scripts once per process before publishing HTML."""
    global _SHARED_ASSETS_READY
    if _SHARED_ASSETS_READY:
        return
    bridge_path = Path(__file__).resolve().parent.parent / "assets" / "result-bridge.js"
    uploaded = upload_game_shared_asset(bridge_path)
    print(
        f"  [shared] Result bridge: {uploaded['url']} "
        f"({uploaded['size']} bytes, etag={uploaded['etag'][:12]})"
    )
    _SHARED_ASSETS_READY = True


def _strip_cloudflare_beacon(data):
    """Remove Cloudflare Browser Insights markup injected after R2 delivery."""
    return _CLOUDFLARE_BEACON_SCRIPT_RE.sub(b"", data)


def _fetch_cdn_html(url, cache_key=None):
    if cache_key:
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}verify={cache_key}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Accept-Encoding": "gzip",
        },
    )
    with urllib.request.urlopen(req, timeout=120, context=SSL_CTX) as resp:
        data = resp.read()
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            data = gzip.decompress(data)
    return data


def _cdn_file_is_valid(slug):
    url = f"{GAME_CDN_URL.rstrip('/')}/game/{slug}/index.html"
    try:
        data = _fetch_cdn_html(url, cache_key=int(time.time()))
        validate_game_html(
            data.decode("utf-8", errors="strict"),
            require_attribution=True,
            require_mix_bridge=True,
        )
        return True
    except Exception as error:
        print(f"  [{slug}] CDN copy needs rebuilding: {error}")
        return False


def _verify_uploaded_game(embed_url, local_index):
    local_data = Path(local_index).read_bytes()
    local_hash = hashlib.sha256(local_data).hexdigest()
    remote_data = _fetch_cdn_html(embed_url, cache_key=local_hash[:16])
    comparable_remote_data = _strip_cloudflare_beacon(remote_data)
    remote_hash = hashlib.sha256(comparable_remote_data).hexdigest()
    if remote_hash != local_hash:
        raise RuntimeError(
            "CDN verification returned different HTML. "
            "Purge the Cloudflare cache and retry the verification."
        )
    validate_game_html(
        remote_data.decode("utf-8", errors="strict"),
        require_attribution=True,
        require_mix_bridge=True,
    )
    return local_hash


class SkipWithWarning(RuntimeError):
    """Raised when a game cannot proceed but the batch should continue."""

    def __init__(self, reason: str, status: str = 'skipped_unknown_family'):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def process_game(game, force=False):
    """Process a single game through the full pipeline.
    
    Args:
        game: dict with game data from queue
        force: if True, re-download and re-upload even if CDN has it
    """
    slug = game["slug"]
    start = time.time()
    today = datetime.now().strftime("%Y-%m-%d")
    game_dir = SPUNKIX_STATIC_DIR / "game" / slug
    local_index = game_dir / "index.html"

    try:
        ensure_game_shared_assets()
        if force:
            cdn_valid = False
        else:
            cdn_valid = _cdn_file_is_valid(slug)
        embed_url = f"{GAME_CDN_URL.rstrip('/')}/game/{slug}/index.html"

        if not cdn_valid:
            update_game_status(slug, "downloading", batch_date=today)
            print(f"  [{slug}] Downloading from {game['payurl']}...")
            download_game(game["payurl"], slug, skip_if_exists=False)

            probe_html = local_index.read_text("utf-8", errors="replace")
            family = detect_game_family(probe_html)
            print(f"  [{slug}] Detected family: {family.name}"
                  + (f" (ad SDKs: {sorted(family.ad_sdks)})" if family.ad_sdks else ""))

            if is_turbowarp_family(family):
                print(f"  [{slug}] Processing HTML (turbowarp)...")
                changes = process_game_html(local_index, slug, game["title"])
                if changes:
                    print(f"  [{slug}] HTML: {', '.join(changes)}")

                update_game_status(slug, "uploading_cdn")
                print(f"  [{slug}] Uploading to CDN...")
                embed_url = upload_game_directory(game_dir, slug)
                print(f"  [{slug}] CDN: {embed_url}")
                print(f"  [{slug}] Verifying uploaded HTML...")
                uploaded_hash = _verify_uploaded_game(embed_url, local_index)
                print(f"  [{slug}] CDN verified: sha256={uploaded_hash[:16]}")

            elif is_iframe_embed_family(family):
                if not IFRAME_EMBED_ENABLED:
                    raise SkipWithWarning(
                        f"{family.name} iframe-embed publishing is disabled"
                        f" (set IFRAME_EMBED_ENABLED=true and GD_SITE_ID after"
                        f" registering a publisher).",
                        status="skipped_iframe_embed",
                    )
                # Strip fragment; browsers keep the query so vendor
                # referrer checks still pass. If we have a publisher
                # siteId for GameDistribution, append it so the vendor
                # does not intercept the embed with a domain block page.
                clean_url = game['payurl'].split('#', 1)[0]
                if family.name == 'gamedistribution' and GD_SITE_ID:
                    sep = '&' if '?' in clean_url else '?'
                    clean_url = f"{clean_url}{sep}siteId={GD_SITE_ID}"
                embed_url = clean_url
                print(f"  [{slug}] iframe-embed publish: {embed_url}")

            elif is_mirror_family(family):
                update_game_status(slug, "mirroring")
                print(f"  [{slug}] Mirroring {family.engine or family.name} game...")
                try:
                    report = mirror_game(
                        entry_url=game["payurl"], slug=slug,
                        title=game["title"], ad_sdks=family.ad_sdks,
                        out_dir=game_dir,
                    )
                except MirrorError as err:
                    raise SkipWithWarning(
                        f"mirror download failed: {err}",
                        status="mirror_verify_failed",
                    )
                print(f"  [{slug}] Mirrored {report.fetched} files, {report.bytes} bytes"
                      + (f", warnings={len(report.warnings)}" if report.warnings else ""))

                update_game_status(slug, "uploading_cdn")
                print(f"  [{slug}] Uploading to CDN...")
                embed_url = upload_game_directory(game_dir, slug)
                print(f"  [{slug}] CDN: {embed_url}")

                print(f"  [{slug}] Verifying mirrored assets on CDN...")
                try:
                    verify_uploaded_mirror(GAME_CDN_URL, slug, game_dir)
                except MirrorError as err:
                    raise SkipWithWarning(
                        f"mirror verify failed: {err}",
                        status="mirror_verify_failed",
                    )
                print(f"  [{slug}] Mirror verified")

            else:
                raise SkipWithWarning(
                    f"unrecognised game family for {game.get('payurl') or 'unknown source'}",
                    status="skipped_unknown_family",
                )
        else:
            print(f"  [{slug}] Valid copy already on CDN, skip download/upload")

        update_game_status(slug, "uploading_thumb")
        thumb_r2_url = None
        if game.get("thumbnail_url"):
            print(f"  [{slug}] Uploading thumbnail...")
            with tempfile.TemporaryDirectory() as tmpdir:
                try:
                    local_thumb = download_thumbnail(game["thumbnail_url"], tmpdir)
                    thumb_r2_url = upload_thumbnail(local_thumb, slug)
                except Exception as e:
                    print(f"  [{slug}] Thumbnail failed (non-fatal): {e}")

        update_game_status(slug, "optimizing")
        print(f"  [{slug}] Optimizing content with LLM...")
        try:
            optimized = optimize_content(game)
            title = optimized["title"]
            description = optimized["description"]
            meta_title = optimized["meta_title"]
            meta_description = optimized["meta_description"]
            print(f"  [{slug}] Content optimized ({len(description)} chars)")
        except Exception as e:
            print(f"  [{slug}] LLM failed, using original: {e}")
            title = game["title"]
            description = compose_description(game)
            meta_title = game["title"]
            meta_description = (game.get("description") or game["title"])[:160]

        update_game_status(slug, "creating_game")
        if game_exists(slug):
            print(f"  [{slug}] Already in Supabase, getting ID...")
            game_id = get_game_id(slug)
        else:
            print(f"  [{slug}] Creating game in Supabase...")
            created = create_game(
                title=title, slug=slug, description=description,
                meta_title=meta_title, meta_description=meta_description,
                embed_url=embed_url, thumbnail_url=thumb_r2_url or "",
                category_id=DEFAULT_CATEGORY,
            )
            game_id = created.get("id") if isinstance(created, dict) else None
            if not game_id and isinstance(created, list) and created:
                game_id = created[0].get("id")

        if not game_id:
            raise RuntimeError("Failed to get game ID from Supabase")
        print(f"  [{slug}] Game ID: {game_id}")

        if game.get("tags"):
            try:
                add_tags(game_id, [t.strip() for t in game["tags"].split(",") if t.strip()])
            except Exception as e:
                print(f"  [{slug}] Tags failed (non-fatal): {e}")

        update_game_status(slug, "translating", game_id=game_id, embed_url=embed_url,
                          thumbnail_r2_url=thumb_r2_url)
        print(f"  [{slug}] Triggering SEO translation...")
        success, output = trigger_translation(game_id, TARGET_LOCALES)
        if not success:
            raise RuntimeError(f"Translation failed: {output[:1000]}")
        print(f"  [{slug}] Translation done")

        update_game_status(slug, "indexing")
        print(f"  [{slug}] Submitting to IndexNow...")
        locales = ["en"] + TARGET_LOCALES
        urls = build_game_urls(slug, locales)
        success, message = submit_urls(urls)
        print(f"  [{slug}] IndexNow: {message}")

        duration = time.time() - start
        update_game_status(slug, "done")
        log_batch(today, slug, "done", duration)
        print(f"  [{slug}] DONE in {duration:.1f}s")
        return True, None

    except SkipWithWarning as skip:
        duration = time.time() - start
        update_game_status(slug, skip.status, error=skip.reason)
        log_batch(today, slug, skip.status, duration, skip.reason)
        print(f"  [{slug}] SKIP ({skip.status}): {skip.reason}")
        return None, skip

    except Exception as e:
        duration = time.time() - start
        error_msg = str(e)
        update_game_status(slug, "failed", error=error_msg)
        log_batch(today, slug, "failed", duration, error_msg)
        print(f"  [{slug}] FAILED: {error_msg}")
        return False, error_msg
