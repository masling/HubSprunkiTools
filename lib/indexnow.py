"""Submit URLs to IndexNow for search engine indexing."""
import json
import urllib.request
from config import INDEXNOW_API_KEY, SITE_URL, SSL_CTX


SEARCH_ENGINES = [
    "https://api.indexnow.org/indexnow",
    "https://www.bing.com/indexnow",
]

def submit_urls(urls):
    if not urls:
        return False, "No URLs provided"
    host = SITE_URL.replace("https://", "").replace("http://", "").rstrip("/")
    payload = {
        "host": host,
        "key": INDEXNOW_API_KEY,
        "keyLocation": f"{SITE_URL}/{INDEXNOW_API_KEY}.txt",
        "urlList": urls,
    }
    results = []
    for engine in SEARCH_ENGINES:
        try:
            req = urllib.request.Request(
                engine,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15, context=SSL_CTX) as resp:
                results.append((engine, resp.status, "OK"))
        except Exception as e:
            results.append((engine, None, str(e)))
    successful = [r for r in results if r[1] and 200 <= r[1] < 300]
    if successful:
        return True, f"Submitted to {len(successful)}/{len(results)} engines"
    return False, "; ".join(f"{e}: {m}" for _, e, m in results)

def build_game_urls(slug, locales):
    urls = []
    for locale in locales:
        if locale == "en":
            urls.append(f"{SITE_URL}/game/{slug}")
        else:
            urls.append(f"{SITE_URL}/{locale}/game/{slug}")
    return urls
