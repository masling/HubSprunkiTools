"""Read game data from the Excel file."""
import openpyxl
from pathlib import Path

def read_games(excel_path):
    """Read all games from the Excel file.
    
    Returns list of dicts with keys:
        row_number, title, title_link, thumbnail_url, slug,
        description, howto, features, why, extdesc, tags, payurl,
        is_published (True if red font = already published)
    """
    # Use data_only=False to preserve formatting, read_only=False for font access
    wb = openpyxl.load_workbook(str(excel_path), read_only=False, data_only=True)
    ws = wb.active
    games = []
    for i, row in enumerate(ws.iter_rows(min_row=2)):
        if not row or not row[11].value:  # skip rows without payurl
            continue
        title_link = str(row[2].value or "")
        slug = _extract_slug(title_link)
        # Check if the row is marked red (already published)
        is_published = _is_red(row[1])
        games.append({
            "row_number": i + 2,
            "title": str(row[4].value or row[1].value or "").strip(),
            "title_link": title_link,
            "thumbnail_url": str(row[3].value or "").strip(),
            "slug": slug,
            "description": str(row[5].value or "").strip(),
            "howto": str(row[6].value or "").strip(),
            "features": str(row[7].value or "").strip(),
            "why": str(row[8].value or "").strip(),
            "extdesc": str(row[9].value or "").strip(),
            "tags": str(row[10].value or "").strip(),
            "payurl": str(row[11].value or "").strip(),
            "is_published": is_published,
        })
    wb.close()
    return games

def _is_red(cell):
    """Check if a cell has red font color (FFFF0000 in ARGB)."""
    font = cell.font
    if font and font.color:
        rgb = getattr(font.color, "rgb", None)
        if isinstance(rgb, str) and rgb == "FFFF0000":
            return True
    return False

def _extract_slug(title_link):
    """Extract slug from the title_link URL."""
    if not title_link:
        return ""
    slug = title_link.rstrip("/").split("/")[-1]
    slug = slug.replace("!", "").replace("'", "")
    return slug.lower()

def compose_description(game):
    """Compose a rich markdown description from the Excel fields."""
    parts = []
    if game.get("description"):
        parts.append(game["description"])
    if game.get("howto"):
        parts.append(f"\n## How to Play\n{game['howto']}")
    if game.get("features"):
        parts.append(f"\n## Features\n{game['features']}")
    if game.get("why"):
        parts.append(f"\n## Why Play\n{game['why']}")
    if game.get("extdesc"):
        parts.append(f"\n{game['extdesc']}")
    return "\n".join(parts)
