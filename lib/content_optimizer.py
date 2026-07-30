"""Optimize game content using LLM (Volcengine Ark / deepseek-v4-flash)."""
import json
import urllib.request
import urllib.error
from config import ARK_API_KEY, ARK_BASE_URL, ARK_MODEL, SSL_CTX


SYSTEM_PROMPT = """You are an expert SEO content writer for a Sprunki/Incredibox gaming website.
Your task is to rewrite game descriptions to be engaging, original, and SEO-optimized.

Rules:
- Write in English
- Keep the game name accurate and consistent
- Make content original (do not copy verbatim from the source)
- Use markdown formatting with ## headings for sections
- Include sections: a compelling intro paragraph, ## How to Play, ## Features, ## Tips & Tricks
- Each section should have 2-4 sentences of helpful, specific content
- meta_title: compelling SEO title, max 60 characters
- meta_description: engaging summary, max 160 characters
- Return ONLY valid JSON, no markdown code blocks"""

def optimize_content(game):
    user_prompt = _build_prompt(game)
    body = json.dumps({
        "model": ARK_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
        "response_format": {"type": "json_object"},
    }).encode()
    url = f"{ARK_BASE_URL.rstrip('/')}/chat/completions"
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {ARK_API_KEY}",
    }, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as resp:
            data = json.loads(resp.read())
        content = data["choices"][0]["message"]["content"]
        content = content.strip()
        if content.startswith("```"):
            content = content.split("\n", 1)[1] if "\n" in content else content[3:]
            if content.endswith("```"):
                content = content[:-3]
            content = content.strip()
        result = json.loads(content)
        return {
            "title": result.get("title", game.get("title", "")),
            "description": result.get("description", ""),
            "meta_title": result.get("meta_title", game.get("title", ""))[:60],
            "meta_description": result.get("meta_description", "")[:160],
        }
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"LLM API error {e.code}: {e.read().decode()[:200]}")
    except (KeyError, json.JSONDecodeError) as e:
        raise RuntimeError(f"LLM response parse error: {e}")

def _build_prompt(game):
    parts = [f"Game title: {game.get('title', '')}"]
    if game.get("description"):
        parts.append(f"Original description: {game['description']}")
    if game.get("howto"):
        parts.append(f"How to play (original): {game['howto']}")
    if game.get("features"):
        parts.append(f"Features (original): {game['features']}")
    if game.get("why"):
        parts.append(f"Why play (original): {game['why']}")
    if game.get("extdesc"):
        parts.append(f"Extended description (original): {game['extdesc']}")
    parts.append("""
Rewrite this game's content to be original and SEO-optimized for a Sprunki games website.
Return JSON with this exact structure:
{
  "title": "the game title (keep it close to original)",
  "description": "full markdown description with ## How to Play and ## Features sections",
  "meta_title": "SEO meta title max 60 chars",
  "meta_description": "SEO meta description max 160 chars"
}""")
    return "\n".join(parts)
