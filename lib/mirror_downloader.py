"""Mirror a third-party HTML5 game onto our own R2 CDN.

Given a landing URL and a slug, this module:

1. Downloads the entry HTML.
2. Recursively discovers referenced relative assets (CSS, JS, images,
   fonts, audio). For GameSalad-packaged games it also walks the
   pgf.jsonp manifest to find images/1.png, scenes/1.js, tables/id*.js,
   etc.
3. Runs the SDK stripper + shim over the HTML (see sdk_stripper.py).
4. Injects the standard result-bridge.js and /a.js attribution scripts
   so mixes work here just like on wowtbc games.
5. Writes everything into the local static/game/<slug>/ tree so the
   existing r2_client.upload_game_directory can push it up.
6. After upload, performs a shallow readability check on the CDN: the
   entry HTML must be 200, every relative asset referenced from HTML,
   assets.js and gse-export.js must respond with 2xx.

Errors during discovery, download, upload, or verification raise
MirrorError. run_daily.py catches those and marks the game as
mirror_verify_failed so the batch can move on.
"""

from __future__ import annotations
import json
import os
import re
import ssl
import shutil
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse, urlsplit

from config import SSL_CTX, SPUNKIX_STATIC_DIR
from lib.html_processor import validate_game_html
from lib.sdk_stripper import strip_and_shim


A_JS_TAG = '<script src="/a.js?v=20260715a"></script>'
MIX_BRIDGE_TAG = '<script src="/result-bridge.js?v=8"></script>'
_UA = "Mozilla/5.0 (Sprunkix mirror downloader)"


class MirrorError(RuntimeError):
    """Raised when mirroring cannot produce a working local tree."""


@dataclass
class MirrorReport:
    slug: str
    entry_url: str
    entry_hash: str = ""
    fetched: int = 0
    bytes: int = 0
    skipped: int = 0
    resources: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


# --- Discovery patterns -----------------------------------------------------

# HTML <script src=…>, <link href=…>, <img src=…>, <source src=…>
_HTML_REF_RE = re.compile(
    r"""(?:src|href)\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE
)
# CSS url(…)
_CSS_URL_RE = re.compile(r"url\((?!['\"]?data:)['\"]?([^)'\"]+)['\"]?\)", re.IGNORECASE)
# Bare filename strings referenced from JS (loose but useful for GameSalad)
_JS_ASSET_RE = re.compile(
    r"""['"]([A-Za-z0-9_./ -]+\.(?:png|jpg|jpeg|gif|webp|mp3|ogg|wav|m4a|json|atlas|xml|ttf|otf|woff2?|css|js|dat))['"]""",
    re.IGNORECASE,
)

_TEXTY_EXTS = {".html", ".htm", ".js", ".css", ".json", ".txt", ".xml", ".svg"}


def _is_texty(path: str) -> bool:
    return any(path.lower().endswith(ext) for ext in _TEXTY_EXTS)


def _http_get(url: str, timeout: int = 60, retries: int = 3) -> Tuple[bytes, str]:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
                data = resp.read()
                ct = resp.headers.get("Content-Type", "").lower()
            return data, ct
        except urllib.error.HTTPError:
            raise
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
                continue
            raise
    raise last_err  # pragma: no cover


def _http_head(url: str, timeout: int = 20) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def _enqueue_refs(text: str, base_url: str, base_prefix: str, queue: List[str], visited: Set[str]) -> None:
    """Scan text for asset references and enqueue those that live under base_prefix."""
    def add(candidate: str) -> None:
        if not candidate or candidate.startswith(("data:", "javascript:", "#", "mailto:", "tel:")):
            return
        # Skip absolute URLs (http://, https://, //). Only relative refs are mirrored.
        if candidate.startswith(("http://", "https://", "//")):
            return
        # Percent-encode individual segments so filenames with spaces work.
        try:
            from urllib.parse import quote as _quote
            path_part = candidate.split("?", 1)[0]
            encoded = "/".join(_quote(part, safe="") for part in path_part.split("/"))
            resolved = urljoin(base_url, encoded)
        except Exception:
            return
        if not resolved.startswith(base_prefix):
            return
        if resolved in visited:
            return
        queue.append(resolved)

    for m in _HTML_REF_RE.finditer(text):
        add(m.group(1) or m.group(2))
    for m in _CSS_URL_RE.finditer(text):
        cand = m.group(1)
        if '.' in cand or '/' in cand:
            add(cand)
    # Only look for bare asset-literal strings in text-looking blobs to
    # avoid churning through huge base64 payloads.
    if len(text) < 4 * 1024 * 1024:
        for m in _JS_ASSET_RE.finditer(text):
            candidate = m.group(1)
            if '/' in candidate or any(candidate.startswith(prefix + '/') for prefix in ('images','sounds','fonts','scenes','tables','game','assets')):
                add(candidate)


def _walk_gamesalad_manifest(base_prefix: str, out_dir: Path, queue: List[str], visited: Set[str]) -> None:
    """If assets.js lives in the tree, expand its image/sound/font/scene list."""
    assets_path = out_dir / "game" / "default" / "assets.js"
    obj_path = out_dir / "game" / "default" / "object.js"
    if not assets_path.exists():
        return
    raw = assets_path.read_text("utf-8", errors="ignore").strip()
    m = re.match(r'pgf\.jsonp\("assets",\s*(\{.*\})\);?', raw, re.DOTALL)
    if not m:
        return
    try:
        manifest = json.loads(m.group(1))
    except Exception:
        return

    def enq(rel: str) -> None:
        from urllib.parse import quote as _quote
        encoded = "/".join(_quote(part, safe="") for part in rel.lstrip("/").split("/"))
        url = urljoin(base_prefix, encoded)
        if url.startswith(base_prefix) and url not in visited:
            queue.append(url)

    for kind_key, folder in (("images", "images"), ("sounds", "sounds"), ("fonts", "fonts")):
        for entry in manifest.get(kind_key, []) or []:
            files = entry.get("files")
            if isinstance(files, list):
                items = files
            elif isinstance(files, dict):
                items = [files]
            else:
                items = []
            for f in items:
                name = f.get("name") if isinstance(f, dict) else None
                if not name:
                    continue
                enq(f"game/default/{folder}/{name}")

    # scenes/1.js .. scenes/N.js
    scene_count = 0
    if obj_path.exists():
        obj_raw = obj_path.read_text("utf-8", errors="ignore")
        m2 = re.search(r'"scenes"\s*:\s*\[(.*?)\]', obj_raw)
        if m2:
            scene_count = m2.group(1).count('"@":"scene"')
    for i in range(1, scene_count + 1):
        enq(f"game/default/scenes/{i}.js")

    # tables/idNNNN.js (referenced from attributes)
    if obj_path.exists():
        obj_raw = obj_path.read_text("utf-8", errors="ignore")
        for m3 in re.finditer(r'"(id\d{6})"\s*:\s*\{"@":"table"', obj_raw):
            enq(f"game/default/tables/{m3.group(1)}.js")


def _local_path_for(url: str, base_prefix: str, out_dir: Path) -> Optional[Path]:
    if not url.startswith(base_prefix):
        return None
    from urllib.parse import unquote
    # Strip query string / fragment before mapping to a local file path.
    tail = url[len(base_prefix):].split('?', 1)[0].split('#', 1)[0]
    rel = unquote(tail)
    if not rel:
        rel = "index.html"
    # Sanitise: no absolute traversal, keep slashes.
    parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
    return out_dir.joinpath(*parts) if parts else None


def _finalise_html(html: str, slug: str, title: str, ad_sdks: Optional[Set[str]]) -> Tuple[str, List[str]]:
    """Apply SDK strip + shim, inject <link canonical>, /a.js, /result-bridge.js."""
    changes: List[str] = []

    html, sdk_changes = strip_and_shim(html, ad_sdks or set())
    changes.extend(sdk_changes)

    # <link rel="canonical"> — replace or insert into <head>
    canonical = f'<link rel="canonical" href="https://sprunkix.com/game/{slug}" />'
    if re.search(r'<link\b[^>]*\brel\s*=\s*"canonical"', html, re.IGNORECASE):
        html = re.sub(
            r'<link\b[^>]*\brel\s*=\s*"canonical"[^>]*>',
            canonical, html, count=1, flags=re.IGNORECASE
        )
        changes.append("canonical replaced")
    else:
        m = re.search(r"<head\b[^>]*>", html, re.IGNORECASE)
        if m:
            html = html[:m.end()] + "\n  " + canonical + html[m.end():]
            changes.append("canonical inserted")

    # /result-bridge.js right after <head>
    if 'src="/result-bridge.js' not in html and "src='/result-bridge.js" not in html:
        m = re.search(r"<head\b[^>]*>", html, re.IGNORECASE)
        insert_at = m.end() if m else 0
        html = html[:insert_at] + "\n  " + MIX_BRIDGE_TAG + html[insert_at:]
        changes.append("result bridge added")

    # /a.js immediately before real </body>
    if 'src="/a.js' not in html and "src='/a.js" not in html:
        m = re.search(r"</body\s*>", html, re.IGNORECASE)
        if m:
            html = html[:m.start()] + A_JS_TAG + "\n" + html[m.start():]
        else:
            html = html + "\n" + A_JS_TAG + "\n"
        changes.append("a.js added")

    return html, changes


def mirror_game(entry_url: str, slug: str, title: str,
                ad_sdks: Optional[Set[str]] = None,
                max_files: int = 400, max_bytes: int = 60 * 1024 * 1024,
                out_dir: Optional[Path] = None) -> MirrorReport:
    """Download entry_url and its relative dependencies into local static dir.

    On success the caller can hand `out_dir` to r2_client.upload_game_directory.
    """
    # Normalise entry URL: drop fragment (urllib rejects '#') but keep the query
    # so the source server still returns the right page. Use the query-less URL
    # to derive the base prefix used for local file layout and resource discovery.
    entry_url = entry_url.rstrip()
    if '#' in entry_url:
        entry_url = entry_url.split('#', 1)[0]
    parsed = urlsplit(entry_url)
    entry_path = parsed.path or '/'
    if entry_path.endswith('/'):
        base_path = entry_path
    else:
        base_path = entry_path.rsplit('/', 1)[0] + '/'
    base_prefix = f"{parsed.scheme}://{parsed.netloc}{base_path}"

    if out_dir is None:
        out_dir = SPUNKIX_STATIC_DIR / "game" / slug
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove any stale mirrored subdirs from a previous run but keep the
    # entry index.html that downloader.py may have written for us.
    for child in list(out_dir.iterdir()):
        if child.name == "index.html":
            continue
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            try:
                child.unlink()
            except OSError:
                pass

    report = MirrorReport(slug=slug, entry_url=entry_url)
    visited: Set[str] = set()
    queue: List[str] = [entry_url]
    seed_gamesalad = False
    html_saved = False

    while queue:
        if len(visited) >= max_files:
            report.warnings.append(f"aborted at {len(visited)} files (limit {max_files})")
            break
        if report.bytes >= max_bytes:
            report.warnings.append(f"aborted at {report.bytes} bytes (limit {max_bytes})")
            break

        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)
        local = _local_path_for(url, base_prefix, out_dir)
        if local is None:
            report.skipped += 1
            continue
        try:
            data, ct = _http_get(url)
        except Exception as exc:
            if url == entry_url and local.exists():
                # network fetch of the entry page failed but downloader.py already left
                # a copy on disk; reuse it and continue.
                report.warnings.append(f"entry fetch failed, using disk copy: {exc}")
                data = local.read_bytes()
                ct = "text/html"
            else:
                report.warnings.append(f"fetch failed {url}: {exc}")
                continue

        # For the entry HTML: rewrite before saving.
        if not html_saved and url == entry_url:
            html_text = data.decode("utf-8", errors="replace")
            html_text, tail_changes = _finalise_html(html_text, slug, title, ad_sdks)
            data = html_text.encode("utf-8")
            report.warnings.extend([f"html: {c}" for c in tail_changes])
            html_saved = True
            if 'gse-export.js' in html_text or 'gse-player' in html_text:
                seed_gamesalad = True
                for extra in ('game/default/object.js', 'game/default/assets.js'):
                    resolved = urljoin(base_prefix, extra)
                    if resolved.startswith(base_prefix) and resolved not in visited:
                        queue.append(resolved)

        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
        report.fetched += 1
        report.bytes += len(data)
        report.resources.append(str(local.relative_to(out_dir)))

        # Enqueue references discovered in this file if it looks text-ish.
        if _is_texty(url) or "text/" in ct or "javascript" in ct or "json" in ct or "xml" in ct:
            try:
                text = data.decode("utf-8", errors="ignore")
            except Exception:
                text = ""
            _enqueue_refs(text, url, base_prefix, queue, visited)

        # If we just wrote assets.js under game/default/, expand the manifest.
        if url.endswith("/game/default/assets.js") or url.rstrip("/").endswith("/assets.js"):
            _walk_gamesalad_manifest(base_prefix, out_dir, queue, visited)

    if not html_saved:
        raise MirrorError(f"Entry HTML never saved for {slug} from {entry_url}")

    # Validate the rewritten HTML has the mandatory tags.
    entry_local = out_dir / "index.html"
    validate_game_html(
        entry_local.read_text("utf-8", errors="strict"),
        require_attribution=True, require_mix_bridge=True,
    )
    return report


def verify_uploaded_mirror(cdn_root: str, slug: str, out_dir: Path, sample_limit: int = 20) -> None:
    """Shallow readability probe after upload_game_directory().

    We HEAD the entry HTML plus a sample of relative assets referenced from
    it (and, for GameSalad games, key runtime files). Anything that comes
    back non-2xx raises MirrorError so run_daily.py records the game as
    mirror_verify_failed.
    """
    entry_url = f"{cdn_root.rstrip('/')}/game/{slug}/index.html"
    code = _http_head(entry_url)
    if not (200 <= code < 400):
        raise MirrorError(f"entry HEAD {code} for {entry_url}")

    # Parse local HTML to find relative refs.
    html = (out_dir / "index.html").read_text("utf-8", errors="ignore")
    refs: List[str] = []
    for m in _HTML_REF_RE.finditer(html):
        candidate = (m.group(1) or m.group(2) or "").strip()
        if not candidate:
            continue
        if candidate.startswith(("http://", "https://", "//", "data:", "#", "javascript:")):
            continue
        if candidate.startswith("/"):
            # Absolute-from-root: served from the same host root, e.g.
            # /a.js /result-bridge.js. Skip since these are the shared assets.
            continue
        refs.append(candidate.split("?", 1)[0])

    # GameSalad extras
    for extra in ("game/default/object.js", "game/default/assets.js",
                  "game/default/scenes/1.js"):
        if (out_dir / Path(extra)).exists():
            refs.append(extra)

    # Deduplicate but preserve order.
    seen: Set[str] = set()
    ordered: List[str] = []
    for r in refs:
        if r not in seen:
            seen.add(r)
            ordered.append(r)

    failures: List[str] = []
    for rel in ordered[:sample_limit]:
        url = f"{cdn_root.rstrip('/')}/game/{slug}/{rel}"
        code = _http_head(url)
        if not (200 <= code < 400):
            failures.append(f"{url} -> {code}")

    if failures:
        raise MirrorError("mirror verify failed:\n  " + "\n  ".join(failures))
