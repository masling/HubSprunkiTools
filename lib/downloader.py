"""Download game HTML files and thumbnails."""
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from config import DOWNLOAD_TIMEOUT, MAX_RETRIES, SPUNKIX_STATIC_DIR, SSL_CTX


def download_game(payurl, slug, skip_if_exists=True):
    """Download game HTML from payurl to static/game/{slug}/index.html."""
    game_dir = SPUNKIX_STATIC_DIR / "game" / slug
    game_dir.mkdir(parents=True, exist_ok=True)
    dest = game_dir / "index.html"

    if skip_if_exists and _valid_existing_file(dest, minimum_size=1000):
        print(f"    File already exists ({dest.stat().st_size // 1024}KB), skipping download")
        return dest

    _download_with_retry(payurl, dest, expected_type="text/html")
    return dest


def download_thumbnail(url, dest_dir, skip_if_exists=True):
    """Download a thumbnail image. Returns the local file path."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = ".webp"
    url_path = urlsplit(url).path.lower()
    for candidate in [".png", ".jpg", ".jpeg", ".webp", ".gif"]:
        if url_path.endswith(candidate):
            ext = candidate
            break
    dest = dest_dir / f"thumb{ext}"

    if skip_if_exists and _valid_existing_file(dest, minimum_size=1):
        return dest

    _download_with_retry(url, dest, expected_type="image/")
    return dest


def _valid_existing_file(path, minimum_size):
    return path.exists() and path.is_file() and path.stat().st_size >= minimum_size


def _download_with_retry(url, dest, timeout=DOWNLOAD_TIMEOUT, expected_type=None):
    """Download a URL atomically with retries."""
    dest = Path(dest)
    temp_path = dest.with_name(f".{dest.name}.download")
    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
                    )
                },
            )
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
                content_type = resp.headers.get_content_type()
                if expected_type and not content_type.lower().startswith(expected_type):
                    raise RuntimeError(
                        f"Unexpected Content-Type '{content_type}' while downloading {url}"
                    )
                with temp_path.open("wb") as output:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())

            if temp_path.stat().st_size == 0:
                raise RuntimeError(f"Downloaded an empty response from {url}")
            temp_path.replace(dest)
            return
        except (urllib.error.URLError, OSError, RuntimeError) as error:
            last_error = error
            temp_path.unlink(missing_ok=True)
            if attempt < MAX_RETRIES:
                wait = 5 * attempt
                print(
                    f"    Download attempt {attempt}/{MAX_RETRIES} failed: "
                    f"{error}, retrying in {wait}s..."
                )
                time.sleep(wait)

    raise RuntimeError(f"Failed to download {url} after {MAX_RETRIES} attempts: {last_error}")
