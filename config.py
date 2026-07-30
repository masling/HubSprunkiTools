"""Configuration management for the game publishing task system."""
import os
import ssl
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env")

# --- Shared SSL context (relaxed for third-party servers) ---
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE
try:
    SSL_CTX.set_ciphers("DEFAULT@SECLEVEL=1")
except ssl.SSLError:
    pass

# --- Resolve project paths ---
BASE_WORK = Path(os.getenv(
    "BASE_WORK_DIR",
    str(Path.home() / "Work" / "yundoc" / "\u6211\u7684\u540c\u6b65\u4e91\u76d8" / "\u51fa\u6d77")
))
SPUNKIX_STATIC_DIR = Path(os.getenv(
    "SPUNKIX_STATIC_DIR",
    str(BASE_WORK / "source" / "2024" / "sprunkiX" / "static")
))
HUBSPRUNKI_DIR = Path(os.getenv(
    "HUBSPRUNKI_DIR",
    str(BASE_WORK / "source" / "2025" / "HubSprunki")
))
EXCEL_PATH = Path(os.getenv(
    "EXCEL_PATH",
    str(BASE_WORK / "docs" / "\u6e38\u620f\u7ad9\u8d44\u6599" / "sprunkin games.xlsx")
))
SPUNKIX_DIR = SPUNKIX_STATIC_DIR.parent
DB_PATH = DATA_DIR / "tasks.db"

# --- Read credentials from existing files ---
def _read_hub_env():
    env_file = HUBSPRUNKI_DIR / ".env.local"
    if not env_file.exists():
        return {}
    result = {}
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip()
    return result

def _read_r2_txt():
    r2_file = SPUNKIX_DIR / "r2.txt"
    if not r2_file.exists():
        return {}
    lines = [l.strip() for l in r2_file.read_text().splitlines() if l.strip()]
    if len(lines) >= 2:
        return {"access_key": lines[0], "secret_key": lines[1], "endpoint": lines[2] if len(lines) > 2 else ""}
    return {}

_hub_env = _read_hub_env()
_r2_game = _read_r2_txt()

# --- Supabase ---
SUPABASE_URL = os.getenv("SUPABASE_URL", _hub_env.get("NEXT_PUBLIC_SUPABASE_URL", "https://wysivncnpvfacgljtmdd.supabase.co"))
SUPABASE_KEY = os.getenv("SUPABASE_KEY", _hub_env.get("SUPABASE_KEY", ""))

# --- R2: Image bucket ---
R2_IMG_ACCOUNT_ID = os.getenv("R2_IMG_ACCOUNT_ID", "65ce3c7b07cc10a59bea1e2b0ef69844")
R2_IMG_ACCESS_KEY = os.getenv("R2_IMG_ACCESS_KEY", "")
R2_IMG_SECRET_KEY = os.getenv("R2_IMG_SECRET_KEY", "")
R2_IMG_BUCKET = os.getenv("R2_IMG_BUCKET", "hubsprunki")
R2_IMG_PUBLIC_URL = os.getenv("R2_IMG_PUBLIC_URL", "https://img.sprunkix.com")

# --- R2: Game CDN bucket ---
R2_GAME_ACCESS_KEY = os.getenv("R2_GAME_ACCESS_KEY", _r2_game.get("access_key", ""))
R2_GAME_SECRET_KEY = os.getenv("R2_GAME_SECRET_KEY", _r2_game.get("secret_key", ""))
R2_GAME_BUCKET = os.getenv("R2_GAME_BUCKET", "games")
R2_GAME_PUBLIC_URL = os.getenv("R2_GAME_PUBLIC_URL", "https://game.sprunkix.com")

# --- IndexNow ---
INDEXNOW_API_KEY = os.getenv("INDEXNOW_API_KEY", _hub_env.get("INDEXNOW_API_KEY", "JUHbN6aHiBAZGOQl5wEHWdi2kunNFwoO"))
SITE_URL = os.getenv("SITE_URL", _hub_env.get("NEXT_PUBLIC_SITE_URL", "https://sprunkix.com"))
GAME_CDN_URL = os.getenv("GAME_CDN_URL", "https://game.sprunkix.com")

# --- LLM (Volcengine Ark) ---
ARK_API_KEY = os.getenv("ARK_API_KEY", _hub_env.get("ARK_API_KEY", ""))
ARK_BASE_URL = os.getenv("ARK_BASE_URL", _hub_env.get("TRANSLATION_VOLCENGINE_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding/v3"))
ARK_MODEL = os.getenv("ARK_MODEL", _hub_env.get("TRANSLATION_VOLCENGINE_MODEL", "deepseek-v4-flash"))

# --- Locales ---
TARGET_LOCALES = [l.strip() for l in os.getenv("TARGET_LOCALES", "de,fr,es,it,ja").split(",") if l.strip()]

# --- Categories ---
CATEGORY_SPRUNKI = os.getenv("CATEGORY_SPRUNKI", "c59c01e4-b88d-473b-a8b3-4a5ce9befdc8")
CATEGORY_PUZZLE = os.getenv("CATEGORY_PUZZLE", "1a3ad611-612d-4ff4-b40c-ea3ab60feeb6")
CATEGORY_SHOOTER = os.getenv("CATEGORY_SHOOTER", "25508f65-6d93-45c2-8ce7-717433ad70f9")
DEFAULT_CATEGORY = CATEGORY_SPRUNKI

# --- Pipeline settings ---
DAILY_BATCH_SIZE = int(os.getenv("DAILY_BATCH_SIZE", "10"))
DOWNLOAD_TIMEOUT = int(os.getenv("DOWNLOAD_TIMEOUT", "120"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))


# --- Iframe-embed families (GameDistribution/Poki/Y8) ---
# These vendors gate embeds by publisher domain. Keep OFF until you have a
# real Publisher siteId; otherwise the iframe will show a "not available
# here" block-and-redirect page instead of the actual game.
IFRAME_EMBED_ENABLED = os.getenv("IFRAME_EMBED_ENABLED", "false").lower() in ("1", "true", "yes")
GD_SITE_ID = os.getenv("GD_SITE_ID", "")

def validate():
    errors = []
    if not SUPABASE_KEY:
        errors.append("SUPABASE_KEY not found (check HubSprunki/.env.local)")
    if not R2_GAME_ACCESS_KEY:
        errors.append("R2_GAME_ACCESS_KEY not found (check sprunkiX/r2.txt)")
    if not ARK_API_KEY:
        errors.append("ARK_API_KEY not found (check HubSprunki/.env.local)")
    return errors

def print_config():
    print(f"Supabase URL: {SUPABASE_URL}")
    print(f"Supabase key: {'set' if SUPABASE_KEY else 'MISSING'}")
    print(f"R2 game access key: {'set' if R2_GAME_ACCESS_KEY else 'MISSING'}")
    print(f"R2 game bucket: {R2_GAME_BUCKET}")
    print(f"R2 img access key: {'set' if R2_IMG_ACCESS_KEY else 'MISSING (fetch from DB)'}")
    print(f"Ark API key: {'set' if ARK_API_KEY else 'MISSING'}")
    print(f"Ark model: {ARK_MODEL}")
    print(f"Static dir: {SPUNKIX_STATIC_DIR}")
    print(f"HubSprunki dir: {HUBSPRUNKI_DIR}")
    print(f"Excel path: {EXCEL_PATH}")
    print(f"DB path: {DB_PATH}")
    print(f"Locales: {TARGET_LOCALES}")
    print(f"Daily batch: {DAILY_BATCH_SIZE}")
