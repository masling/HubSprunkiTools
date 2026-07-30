"""Rewrite HTML to remove third-party ad SDK loaders while keeping the game
itself playable.

Original vendor HTML tends to do two things we cannot leave in place when
we self-host:

1. Inject a remote SDK script tag (GameMonetize, GameDistribution, Poki,
   Y8, ...). Those hits attribute traffic and revenue to the original
   host, and often violate our own CSP.

2. Call SDK entry points inline (e.g. `sdk.showBanner()`,
   `gdsdk.preloadAd(...)`) without ever guarding for the SDK not being
   present. Once the loader script is gone those calls throw
   ReferenceError and stop the game boot.

The stripper's job is to:

* delete the loader scripts (idempotent, safe if not present);
* prepend a very small window shim that gives every known global a
  no-op object so the inline calls succeed silently;
* return a list of change strings for the pipeline log.
"""

from __future__ import annotations
import re
from typing import Iterable, List, Set, Tuple


# --- Vendor loader patterns -------------------------------------------------
#
# We match whole <script>…</script> blocks so we do not leave hanging tags.
# The patterns intentionally accept both attribute orderings and both
# quote styles. They target the LOADER that injects a remote SDK, not the
# entire inline vendor code (some of that inline code is glue we can leave,
# since the shim below neutralises the runtime calls).

_LOADER_SCRIPT_PATTERNS = {
    # GameMonetize: (function(a,b,c){...src="https://api.gamemonetize.com/sdk.js"...})(document,"script","gamemonetize-sdk");
    "gamemonetize": re.compile(
        r"<script\b[^>]*>[^<]*?"
        r"(?:api\.gamemonetize\.com/sdk\.js|gamemonetize-sdk)"
        r".*?</script>",
        re.IGNORECASE | re.DOTALL,
    ),
    # GameDistribution: <script src="https://html5.gamedistribution.com/libs/gd/api.js"></script>
    "gamedistribution_ext": re.compile(
        r"<script\b[^>]*\bsrc\s*=\s*(?:\"|')[^\"']*gamedistribution\.com/libs/gd/api\.js[^\"']*(?:\"|')[^>]*>\s*</script>",
        re.IGNORECASE,
    ),
    # GameDistribution: inline loader that appends /libs/gd/api.js
    "gamedistribution_inline": re.compile(
        r"<script\b[^>]*>[^<]*?(?:gdsdk|GD_OPTIONS|gamedistribution\.com/libs/gd/api\.js).*?</script>",
        re.IGNORECASE | re.DOTALL,
    ),
    # Poki: <script src="//game-cdn.poki.com/scripts/v2/poki-sdk.js"></script>
    "poki": re.compile(
        r"<script\b[^>]*\bsrc\s*=\s*(?:\"|')[^\"']*poki-sdk\.js[^\"']*(?:\"|')[^>]*>\s*</script>",
        re.IGNORECASE,
    ),
    # Y8: <script src="//cdn.y8.com/api/y8.js"></script>
    "y8": re.compile(
        r"<script\b[^>]*\bsrc\s*=\s*(?:\"|')[^\"']*y8\.com/api/y8\.js[^\"']*(?:\"|')[^>]*>\s*</script>",
        re.IGNORECASE,
    ),
}


# --- Runtime shim -----------------------------------------------------------
#
# Injected once, right after <head>, before any inline SDK glue runs. Adds
# noop objects for the known globals so calls like `sdk.showBanner()` do
# nothing instead of throwing.

_SHIM_MARKER = "sprunkix-sdk-shim"

_SHIM_TAG = (
    '<script data-injected="' + _SHIM_MARKER + '">'
    "(function(g){"
    "var noop=function(){};"
    "var proxy={showBanner:noop,showAd:noop,preloadAd:noop,pauseGame:noop,resumeGame:noop,"
    "gameLoadingStart:noop,gameLoadingFinished:noop,gameplayStart:noop,gameplayStop:noop,"
    "happyTime:noop,commercialBreak:function(){return Promise.resolve();},"
    "rewardedBreak:function(){return Promise.resolve();},"
    "shareableURL:function(){return Promise.resolve('');}};"
    "var names=['sdk','gdsdk','gd_sdk','PokiSDK','Y8'];"
    "for(var i=0;i<names.length;i++){if(typeof g[names[i]]==='undefined'){g[names[i]]=proxy;}}"
    "if(typeof g.SDK_OPTIONS==='undefined'){g.SDK_OPTIONS={onEvent:noop};}"
    "if(typeof g.GD_OPTIONS==='undefined'){g.GD_OPTIONS={onEvent:noop};}"
    "})(window);"
    "</script>"
)


# --- Public API -------------------------------------------------------------

_HEAD_OPEN_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)


def strip_and_shim(html: str, ad_sdks: Iterable[str] | None = None) -> Tuple[str, List[str]]:
    """Return (rewritten_html, list_of_changes).

    ad_sdks is a hint list of SDK families we know are present. When None,
    we run every stripper conservatively.
    """
    changes: List[str] = []
    ad_sdks_set: Set[str] = set(ad_sdks or []) or set(_LOADER_SCRIPT_PATTERNS.keys())

    for sdk in list(_LOADER_SCRIPT_PATTERNS.keys()):
        # Match the pattern key against SDK hint set. gamedistribution has
        # two patterns, both keyed by prefix.
        if sdk not in ad_sdks_set and not any(sdk.startswith(hint) for hint in ad_sdks_set):
            # If the hint list did not mention this SDK, still try — some
            # patterns are very specific (poki-sdk.js) and safe to run.
            pass
        pattern = _LOADER_SCRIPT_PATTERNS[sdk]
        new_html, n = pattern.subn("", html)
        if n > 0:
            html = new_html
            changes.append(f"stripped {sdk} loader ({n})")

    # Inject shim once
    if _SHIM_MARKER not in html:
        m = _HEAD_OPEN_RE.search(html)
        if m:
            html = html[:m.end()] + "\n" + _SHIM_TAG + html[m.end():]
            changes.append("injected sdk shim")
        else:
            # No <head> tag? prepend to the doc; that is unusual but
            # keeps the shim before any inline script runs.
            html = _SHIM_TAG + "\n" + html
            changes.append("injected sdk shim (no head)")

    return html, changes
