"""Identify what "family" a third-party game HTML belongs to.

The pipeline is originally built around TurboWarp-packaged Scratch games.
Now that we take feeds from GameMonetize / GameSalad / GameDistribution /
etc., we need to route each download to the right processor.

detect() takes the raw HTML text (as decoded str) of the source landing
page and returns a small named tuple describing the family. The current
pipeline uses only .name; the extra hints are recorded so the mirror
downloader can pick the right resource-discovery strategy.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, Set
import re


@dataclass(frozen=True)
class GameFamily:
    name: str                    # 'turbowarp' | 'gamesalad' | 'gamedistribution' | 'poki' | 'unity' | 'generic_html5' | 'unknown'
    engine: Optional[str] = None # e.g. 'turbowarp', 'gamesalad', 'unity-webgl'
    ad_sdks: Set[str] = field(default_factory=set) # subset of {'gamemonetize','gamedistribution','poki','y8'}


# --- regex hints (case-insensitive, single line matches allowed) -----------
_TURBOWARP_HINTS = (
    re.compile(r"packager\.turbowarp\.org",           re.IGNORECASE),
    re.compile(r"TurboWarp\s+Packager",               re.IGNORECASE),
    re.compile(r"scaffolding[-.]?full\.js",            re.IGNORECASE),
    re.compile(r'data-content-type="turbowarp"',       re.IGNORECASE),
    # wowtbc-hosted files usually include a base64-encoded "data=…" blob and
    # a call to decodeChunk(…), unique to the TurboWarp packager output.
    re.compile(r"decodeChunk\(\d+\)",                  re.IGNORECASE),
)
_GAMESALAD_HINTS = (
    re.compile(r"gse-export\.js",                      re.IGNORECASE),
    re.compile(r'id="gse-player"',                     re.IGNORECASE),
    re.compile(r"window\.onEngineLoad\s*=",            re.IGNORECASE),
    re.compile(r"gs\.PathResolver",                    re.IGNORECASE),
)
_GAMEDISTRIBUTION_HINTS = (
    re.compile(r"html5\.gamedistribution\.com",        re.IGNORECASE),
    re.compile(r"gamedistribution\.com/libs/gd/api\.js", re.IGNORECASE),
    re.compile(r"GD_OPTIONS",                          re.IGNORECASE),
)
_POKI_HINTS = (
    re.compile(r"PokiSDK",                             re.IGNORECASE),
    re.compile(r"//game-cdn\.poki\.com",               re.IGNORECASE),
    re.compile(r"poki-sdk\.js",                        re.IGNORECASE),
)
_Y8_HINTS = (
    re.compile(r"Y8[_.]SDK",                           re.IGNORECASE),
    re.compile(r"//cdn\.y8\.com/api/y8\.js",           re.IGNORECASE),
)
_UNITY_HINTS = (
    re.compile(r"UnityLoader\.",                       re.IGNORECASE),
    re.compile(r"createUnityInstance",                 re.IGNORECASE),
    re.compile(r"unity[a-z-]*\.loader\.js",            re.IGNORECASE),
    re.compile(r"UnityProgress",                       re.IGNORECASE),
)
_GAMEMONETIZE_HINTS = (
    re.compile(r"api\.gamemonetize\.com/sdk\.js",      re.IGNORECASE),
    re.compile(r"GAMEMONETIZE_GAME_ID",                re.IGNORECASE),
    re.compile(r"SDK_OPTIONS\s*=",                     re.IGNORECASE),
)

# --- public API -------------------------------------------------------------

def _has_any(html: str, patterns) -> bool:
    return any(p.search(html) for p in patterns)


def _detect_ad_sdks(html: str) -> Set[str]:
    sdks: Set[str] = set()
    if _has_any(html, _GAMEMONETIZE_HINTS):     sdks.add("gamemonetize")
    if _has_any(html, _GAMEDISTRIBUTION_HINTS): sdks.add("gamedistribution")
    if _has_any(html, _POKI_HINTS):             sdks.add("poki")
    if _has_any(html, _Y8_HINTS):               sdks.add("y8")
    return sdks


def detect(html: str) -> GameFamily:
    """Classify a downloaded landing page.

    Priority: TurboWarp first (fastest, most common) → engine-specific
    families → generic HTML5 fallback → unknown when nothing at all
    matches (empty/binary/dead source).
    """
    if not html or not html.strip():
        return GameFamily(name="unknown")

    ad_sdks = _detect_ad_sdks(html)

    if _has_any(html, _TURBOWARP_HINTS):
        return GameFamily(name="turbowarp", engine="turbowarp", ad_sdks=ad_sdks)

    if _has_any(html, _GAMESALAD_HINTS):
        return GameFamily(name="gamesalad", engine="gamesalad", ad_sdks=ad_sdks)

    if _has_any(html, _UNITY_HINTS):
        return GameFamily(name="unity", engine="unity-webgl", ad_sdks=ad_sdks)

    if _has_any(html, _GAMEDISTRIBUTION_HINTS):
        return GameFamily(name="gamedistribution", ad_sdks=ad_sdks)

    if _has_any(html, _POKI_HINTS):
        return GameFamily(name="poki", ad_sdks=ad_sdks)

    if _has_any(html, _Y8_HINTS):
        return GameFamily(name="y8", ad_sdks=ad_sdks)

    # If we can at least see a <canvas> / <iframe> / a <script src="…">, treat
    # it as a generic HTML5 game we can still try to mirror. Otherwise mark
    # it unknown so run_daily.py records a warning and skips.
    if re.search(r"<canvas\b", html, re.IGNORECASE) or re.search(r"<script\b", html, re.IGNORECASE):
        return GameFamily(name="generic_html5", ad_sdks=ad_sdks)

    return GameFamily(name="unknown")


def is_mirror_family(family: GameFamily) -> bool:
    """Families whose HTML+asset tree we can mirror onto our own CDN."""
    return family.name in {"gamesalad", "unity", "generic_html5"}

def is_iframe_embed_family(family: GameFamily) -> bool:
    """Families that require a remote loader + cross-origin iframe. We can
    embed them as-is on the site but not mirror their static tree.
    """
    return family.name in {"gamedistribution", "poki", "y8"}


def is_turbowarp_family(family: GameFamily) -> bool:
    return family.name == "turbowarp"
