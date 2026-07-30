"""Supabase REST API client for creating and managing games."""
import json
import time
import urllib.request
import urllib.error
from config import SUPABASE_URL, SUPABASE_KEY, DEFAULT_CATEGORY, MAX_RETRIES, SSL_CTX


def _headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }

def _request(method, path, body=None, retries=None):
    retries = retries or MAX_RETRIES
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    data = json.dumps(body).encode() if body else None
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=_headers(), method=method)
            with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            error_body = e.read().decode()
            raise RuntimeError(f"Supabase API error {e.code}: {error_body}") from e
        except (urllib.error.URLError, OSError) as e:
            last_error = e
            if attempt < retries:
                time.sleep(3 * attempt)
    raise RuntimeError(f"Supabase request failed after {retries} attempts: {last_error}")

def game_exists(slug):
    try:
        data = _request("GET", f"games?select=id&slug=eq.{slug}&limit=1")
        return len(data) > 0
    except RuntimeError:
        return False

def get_game_id(slug):
    data = _request("GET", f"games?select=id&slug=eq.{slug}&limit=1")
    return data[0]["id"] if data else None

def create_game(title, slug, description, meta_title, meta_description,
                embed_url, thumbnail_url, category_id=None, is_published=True,
                player_layout="wide"):
    body = {
        "title": title,
        "slug": slug,
        "description": description,
        "meta_title": meta_title,
        "meta_description": meta_description,
        "embed_url": embed_url,
        "thumbnail_url": thumbnail_url,
        "category_id": category_id or DEFAULT_CATEGORY,
        "is_published": is_published,
        "is_featured": False,
        "player_layout": player_layout,
    }
    result = _request("POST", "games", body)
    return result[0] if isinstance(result, list) else result

def update_game(game_id, **fields):
    _request("PATCH", f"games?id=eq.{game_id}", fields)

def add_tags(game_id, tag_names):
    if not tag_names:
        return
    for tag_name in tag_names:
        tag_name = tag_name.strip()
        if not tag_name:
            continue
        tag_slug = tag_name.lower().replace(" ", "-")
        existing = _request("GET", f"tags?select=id&slug=eq.{tag_slug}&limit=1")
        if existing:
            tag_id = existing[0]["id"]
        else:
            created = _request("POST", "tags", {"name": tag_name, "slug": tag_slug})
            tag_id = created[0]["id"] if isinstance(created, list) else created["id"]
        try:
            _request("POST", "game_tags", {"game_id": game_id, "tag_id": tag_id})
        except RuntimeError:
            pass
