"""R2/S3 client for uploading game files and thumbnails to Cloudflare R2."""
import boto3
import os
import ssl
import gzip
import io
import json
import urllib.request
from pathlib import Path
from config import (
    R2_IMG_ACCOUNT_ID, R2_IMG_ACCESS_KEY, R2_IMG_SECRET_KEY, R2_IMG_BUCKET, R2_IMG_PUBLIC_URL,
    R2_GAME_ACCESS_KEY, R2_GAME_SECRET_KEY, R2_GAME_BUCKET, R2_GAME_PUBLIC_URL,
    SUPABASE_URL, SUPABASE_KEY, SSL_CTX,
)

R2_ENDPOINT = f"https://{R2_IMG_ACCOUNT_ID}.r2.cloudflarestorage.com"
_img_creds_cache = None

# File types worth gzip compressing
GZIP_TYPES = {".html", ".js", ".css", ".json", ".svg", ".txt"}

def _fetch_img_creds_from_db():
    global _img_creds_cache
    if _img_creds_cache:
        return _img_creds_cache
    try:
        url = f"{SUPABASE_URL}/rest/v1/site_settings?select=r2_access_key_id,r2_secret_access_key,r2_bucket_name,r2_public_url"
        req = urllib.request.Request(url, headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"})
        with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as resp:
            data = json.loads(resp.read())
            if data and isinstance(data, list):
                _img_creds_cache = {
                    "access_key": data[0].get("r2_access_key_id", ""),
                    "secret_key": data[0].get("r2_secret_access_key", ""),
                    "bucket": data[0].get("r2_bucket_name", R2_IMG_BUCKET),
                    "public_url": data[0].get("r2_public_url", R2_IMG_PUBLIC_URL),
                }
                return _img_creds_cache
    except Exception as e:
        print(f"Warning: Could not fetch R2 image creds from DB: {e}")
    return None

def _get_img_creds():
    if R2_IMG_ACCESS_KEY and R2_IMG_SECRET_KEY:
        return {"access_key": R2_IMG_ACCESS_KEY, "secret_key": R2_IMG_SECRET_KEY,
                "bucket": R2_IMG_BUCKET, "public_url": R2_IMG_PUBLIC_URL}
    creds = _fetch_img_creds_from_db()
    if creds:
        return creds
    raise RuntimeError("R2 image credentials not available")

def _img_client():
    creds = _get_img_creds()
    return boto3.client("s3", endpoint_url=R2_ENDPOINT,
        aws_access_key_id=creds["access_key"], aws_secret_access_key=creds["secret_key"],
        region_name="auto"), creds

def _game_client():
    return boto3.client("s3", endpoint_url=R2_ENDPOINT,
        aws_access_key_id=R2_GAME_ACCESS_KEY, aws_secret_access_key=R2_GAME_SECRET_KEY,
        region_name="auto")

def upload_thumbnail(local_path, slug):
    local_path = Path(local_path)
    ext = local_path.suffix or ".webp"
    key = f"games/{slug}{ext}"
    client, creds = _img_client()
    client.upload_file(str(local_path), creds["bucket"], key,
        ExtraArgs={"ContentType": _content_type(ext), "ACL": "public-read"})
    return f"{creds['public_url'].rstrip('/')}/{key}"

def upload_game_shared_asset(local_path, key=None):
    """Upload a shared browser asset to the root of the game CDN bucket."""
    local_path = Path(local_path)
    key = key or local_path.name
    data = local_path.read_bytes()
    client = _game_client()
    response = client.put_object(
        Bucket=R2_GAME_BUCKET,
        Key=key,
        Body=data,
        ContentType=_content_type(local_path.suffix.lower()),
        CacheControl="public, max-age=3600",
        ACL="public-read",
    )
    return {
        "key": key,
        "size": len(data),
        "etag": str(response.get("ETag", "")).strip('"'),
        "url": f"{R2_GAME_PUBLIC_URL.rstrip('/')}/{key}",
    }

def upload_game_directory(game_dir, slug):
    """Upload entire game directory to R2. Gzip compresses text files."""
    game_dir = Path(game_dir)
    client = _game_client()
    embed_url = None
    uploaded = 0
    total_orig = 0
    total_compressed = 0

    for file_path in game_dir.rglob("*"):
        if not file_path.is_file() or file_path.name == ".DS_Store":
            continue
        rel = file_path.relative_to(game_dir)
        key = f"game/{slug}/{rel.as_posix()}"
        ext = file_path.suffix.lower()
        content_type = _content_type(ext)
        orig_size = file_path.stat().st_size
        total_orig += orig_size

        # Game entry HTML is mutable, so cache it briefly. Other game assets are
        # immutable for a published game and can stay at the edge much longer.
        cache_control = (
            "public, max-age=86400, stale-while-revalidate=604800"
            if rel.name == "index.html" and len(rel.parts) == 1
            else "public, max-age=31536000, immutable"
        )
        extra = {
            "ContentType": content_type,
            "CacheControl": cache_control,
            "ACL": "public-read",
        }

        # Gzip compress text-based files
        if ext in GZIP_TYPES and orig_size > 1024:
            raw = file_path.read_bytes()
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9) as gz:
                gz.write(raw)
            compressed = buf.getvalue()
            if len(compressed) < orig_size:
                client.put_object(Bucket=R2_GAME_BUCKET, Key=key, Body=compressed,
                    ContentType=content_type, ContentEncoding="gzip",
                    CacheControl=cache_control, ACL="public-read")
                total_compressed += len(compressed)
                uploaded += 1
                if rel.name == "index.html" and len(rel.parts) == 1:
                    embed_url = f"{R2_GAME_PUBLIC_URL.rstrip('/')}/{key}"
                continue

        # Upload uncompressed
        client.upload_file(str(file_path), R2_GAME_BUCKET, key, ExtraArgs=extra)
        total_compressed += orig_size
        uploaded += 1
        if rel.name == "index.html" and len(rel.parts) == 1:
            embed_url = f"{R2_GAME_PUBLIC_URL.rstrip('/')}/{key}"

    if not embed_url:
        embed_url = f"{R2_GAME_PUBLIC_URL.rstrip('/')}/game/{slug}/index.html"
    saved = total_orig - total_compressed
    pct = (saved / total_orig * 100) if total_orig else 0
    print(f"    Uploaded {uploaded} files, {total_orig // 1024}KB -> {total_compressed // 1024}KB ({pct:.0f}% saved)")
    return embed_url

def _content_type(ext):
    return {
        ".html": "text/html", ".js": "application/javascript", ".css": "text/css",
        ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml",
        ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
        ".json": "application/json", ".woff": "font/woff", ".woff2": "font/woff2",
        ".ttf": "font/ttf", ".otf": "font/otf", ".txt": "text/plain",
    }.get(ext.lower(), "application/octet-stream")
