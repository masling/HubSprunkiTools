"""Safely process downloaded game HTML before uploading it to the CDN."""
import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from config import SITE_URL

A_JS_TAG = '<script src="/a.js?v=20260715a"></script>'
MIX_BRIDGE_TAG = '<script src="/result-bridge.js?v=8"></script>'

_SCRIPT_TOKEN_RE = re.compile(r"<script\b[^>]*>|</script\s*>", re.IGNORECASE | re.DOTALL)
_SRC_RE = re.compile(
    r"""\bsrc\s*=\s*(?:(["'])(.*?)\1|([^\s"'=<>`]+))""",
    re.IGNORECASE | re.DOTALL,
)
_BODY_CLOSE_RE = re.compile(r"</body\s*>", re.IGNORECASE)
_HTML_CLOSE_RE = re.compile(r"</html\s*>", re.IGNORECASE)
_ATTRIBUTION_TAG_RE = re.compile(
    r"""[ \t]*<script\b[^>]*\bsrc\s*=\s*(?:"/a\.js(?:\?[^"]*)?"|'/a\.js(?:\?[^']*)?')[^>]*>\s*</script\s*>[ \t]*(?:\r?\n)?""",
    re.IGNORECASE | re.DOTALL,
)
_MIX_BRIDGE_TAG_RE = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*(?:"/result-bridge\.js(?:\?[^"]*)?"|'/result-bridge\.js(?:\?[^']*)?')[^>]*>\s*</script\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_TITLE_RE = re.compile(r"<title\b[^>]*>.*?</title\s*>", re.IGNORECASE | re.DOTALL)
_CANONICAL_RE = re.compile(
    r"""<link\b(?=[^>]*\brel\s*=\s*(?:"[^"]*\bcanonical\b[^"]*"|'[^']*\bcanonical\b[^']*'))[^>]*>""",
    re.IGNORECASE | re.DOTALL,
)
_LOADING_H1_RE = re.compile(
    r"""<h1\b(?=[^>]*\bclass\s*=\s*(?:"[^"]*\bloading-text\b[^"]*"|'[^']*\bloading-text\b[^']*'))[^>]*>.*?</h1\s*>""",
    re.IGNORECASE | re.DOTALL,
)


def process_game_html(html_path, slug, title):
    """Process a game HTML file in place without changing inline scripts."""
    html_path = Path(html_path)
    original = html_path.read_text(encoding="utf-8", errors="strict")
    original_scripts = _script_inventory(original, exclude_managed=True)
    changes = []

    html = _update_markup_before_scripts(original, slug, title, changes)

    if _MIX_BRIDGE_TAG_RE.search(html):
        updated = _MIX_BRIDGE_TAG_RE.sub(MIX_BRIDGE_TAG, html, count=1)
        if updated != html:
            changes.append("result bridge updated")
        html = updated
    else:
        html = _insert_at_document_start(html, MIX_BRIDGE_TAG)
        changes.append("result bridge added")

    if _ATTRIBUTION_TAG_RE.search(html):
        without_attribution = _ATTRIBUTION_TAG_RE.sub("", html)
        updated = _insert_before_real_body_close(without_attribution, A_JS_TAG)
        if updated != html:
            changes.append("a.js repositioned")
        html = updated
    else:
        html = _insert_before_real_body_close(html, A_JS_TAG)
        changes.append("a.js added")

    processed_scripts = _script_inventory(html, exclude_managed=True)
    if processed_scripts != original_scripts:
        raise ValueError("HTML processing changed the original game scripts")

    validate_game_html(html, require_attribution=True, require_mix_bridge=True)

    if html != original:
        _atomic_write_text(html_path, html)
    return changes


def validate_game_html(html, require_attribution=False, require_mix_bridge=False):
    """Raise ValueError when the HTML no longer contains executable game code."""
    scripts = list(_iter_script_elements(html))
    if not scripts:
        raise ValueError("Game HTML contains no executable script elements")

    inline_code = "\n".join(body for src, body in scripts if src is None)
    runnable_markers = (
        "Scaffolding.Scaffolding",
        "vm.loadProject",
        "new Scaffolding",
        "new window.Scaffolding",
    )
    raw_markers = {marker for marker in runnable_markers if marker in html}
    if raw_markers and not any(marker in inline_code for marker in raw_markers):
        raise ValueError(
            "Game startup code is not inside an executable script element; "
            "the HTML is probably truncated or corrupted"
        )

    if require_attribution and not _has_attribution_script(html):
        raise ValueError("Game HTML is missing the attribution script")
    if require_mix_bridge and not _has_mix_bridge_script(html):
        raise ValueError("Game HTML is missing the result bridge script")
    if require_attribution:
        attribution_matches = list(_ATTRIBUTION_TAG_RE.finditer(html))
        boundary_matches = _real_document_end_matches(html)
        if not attribution_matches or not boundary_matches:
            raise ValueError("Game HTML has no verifiable attribution/document boundary")
        attribution = attribution_matches[-1]
        final_boundary = boundary_matches[-1]
        if attribution.end() > final_boundary.start():
            raise ValueError("Attribution script is outside the document body")
    return True


def _update_markup_before_scripts(html, slug, title, changes):
    first_script = re.search(r"<script\b", html, re.IGNORECASE)
    boundary = first_script.start() if first_script else len(html)
    markup = html[:boundary]
    remainder = html[boundary:]

    safe_title = escape(str(title), quote=True)
    title_tag = f"<title>{safe_title}</title>"
    if _TITLE_RE.search(markup):
        updated = _TITLE_RE.sub(title_tag, markup, count=1)
        if updated != markup:
            changes.append("title updated")
        markup = updated
    else:
        markup, changed = _insert_after_opening_tag(markup, "head", title_tag)
        if changed:
            changes.append("title added")

    canonical_url = escape(f"{SITE_URL.rstrip('/')}/game/{slug}", quote=True)
    canonical_tag = f'<link rel="canonical" href="{canonical_url}" />'
    if _CANONICAL_RE.search(markup):
        updated = _CANONICAL_RE.sub(canonical_tag, markup, count=1)
        if updated != markup:
            changes.append("canonical updated")
        markup = updated
    else:
        markup, changed = _insert_after_opening_tag(markup, "head", canonical_tag)
        if changed:
            changes.append("canonical added")

    h1_tag = f'<h1 class="loading-text">{safe_title}</h1>'
    if _LOADING_H1_RE.search(markup):
        updated = _LOADING_H1_RE.sub(h1_tag, markup, count=1)
        if updated != markup:
            changes.append("loading-text replaced")
        markup = updated
    else:
        markup, changed = _insert_after_opening_tag(markup, "body", h1_tag)
        if changed:
            changes.append("loading-text added")

    return markup + remainder


def _insert_after_opening_tag(markup, tag_name, content):
    pattern = re.compile(rf"(<{tag_name}\b[^>]*>)", re.IGNORECASE)
    if not pattern.search(markup):
        return markup, False
    return pattern.sub(rf"\1\n  {content}", markup, count=1), True


def _insert_at_document_start(html, tag):
    """Insert a synchronous bootstrap before any game script can run."""
    first_script = re.search(r"<script\b", html, re.IGNORECASE)
    if first_script:
        return html[:first_script.start()] + f"{tag}\n" + html[first_script.start():]
    return f"{tag}\n{html}"


def _iter_script_elements(html):
    """Yield (src, body) for script elements using browser-like raw-text rules."""
    open_match = None
    open_src = None
    for match in _SCRIPT_TOKEN_RE.finditer(html):
        token = match.group(0)
        is_close = token.lstrip().lower().startswith("</script")
        if open_match is None:
            if is_close:
                continue
            open_match = match
            open_src = _script_src(token)
            continue
        if is_close:
            yield open_src, html[open_match.end():match.start()]
            open_match = None
            open_src = None


def _script_inventory(html, exclude_managed=False):
    inventory = []
    for src, body in _iter_script_elements(html):
        if exclude_managed and src and _is_managed_src(src):
            continue
        inventory.append(("external", src) if src else ("inline", len(body)))
    return inventory


def _script_src(opening_tag):
    match = _SRC_RE.search(opening_tag)
    if not match:
        return None
    return match.group(2) if match.group(1) else match.group(3)


def _is_attribution_src(src):
    path = urlsplit(src).path
    return path in ("/a.js", "a.js")


def _is_mix_bridge_src(src):
    path = urlsplit(src).path
    return path in ("/result-bridge.js", "result-bridge.js")


def _is_managed_src(src):
    return _is_attribution_src(src) or _is_mix_bridge_src(src)


def _has_attribution_script(html):
    return any(src and _is_attribution_src(src) for src, _ in _iter_script_elements(html))


def _has_mix_bridge_script(html):
    return any(src and _is_mix_bridge_src(src) for src, _ in _iter_script_elements(html))


def _insert_before_real_body_close(html, tag):
    matches = _real_document_end_matches(html)
    if not matches:
        return html + f"\n  {tag}\n"
    match = matches[-1]
    return html[:match.start()] + f"  {tag}\n" + html[match.start():]


def _real_document_end_matches(html):
    spans = []
    open_start = None
    for match in _SCRIPT_TOKEN_RE.finditer(html):
        is_close = match.group(0).lstrip().lower().startswith("</script")
        if open_start is None:
            if not is_close:
                open_start = match.start()
        elif is_close:
            spans.append((open_start, match.end()))
            open_start = None
    if open_start is not None:
        spans.append((open_start, len(html)))

    def outside_scripts(match):
        return not any(start <= match.start() < end for start, end in spans)

    body_matches = [match for match in _BODY_CLOSE_RE.finditer(html) if outside_scripts(match)]
    if body_matches:
        return body_matches
    return [match for match in _HTML_CLOSE_RE.finditer(html) if outside_scripts(match)]


def _atomic_write_text(path, content):
    temp_path = path.with_name(f".{path.name}.tmp")
    temp_path.write_text(content, encoding="utf-8")
    temp_path.replace(path)
