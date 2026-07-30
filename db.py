"""SQLite database for tracking game publishing tasks."""
import sqlite3
from datetime import datetime, date
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS games_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    row_number INTEGER,
    title TEXT NOT NULL,
    title_link TEXT,
    thumbnail_url TEXT,
    slug TEXT NOT NULL UNIQUE,
    description TEXT,
    howto TEXT,
    features TEXT,
    why TEXT,
    extdesc TEXT,
    tags TEXT,
    payurl TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    game_id TEXT,
    embed_url TEXT,
    thumbnail_r2_url TEXT,
    error TEXT,
    batch_date TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS batch_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_date TEXT NOT NULL,
    game_slug TEXT NOT NULL,
    status TEXT NOT NULL,
    duration_sec REAL,
    error TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_games_status ON games_queue(status);
CREATE INDEX IF NOT EXISTS idx_games_batch ON games_queue(batch_date);
CREATE INDEX IF NOT EXISTS idx_batch_date ON batch_log(batch_date);
"""

def get_conn():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn

def upsert_game(row: dict):
    conn = get_conn()
    conn.execute("""
        INSERT INTO games_queue (row_number, title, title_link, thumbnail_url, slug,
            description, howto, features, why, extdesc, tags, payurl)
        VALUES (:row_number, :title, :title_link, :thumbnail_url, :slug,
            :description, :howto, :features, :why, :extdesc, :tags, :payurl)
        ON CONFLICT(slug) DO UPDATE SET
            title=excluded.title, payurl=excluded.payurl,
            thumbnail_url=excluded.thumbnail_url,
            description=excluded.description,
            howto=excluded.howto, features=excluded.features,
            why=excluded.why, extdesc=excluded.extdesc,
            updated_at=datetime('now')
    """, row)
    conn.commit()
    conn.close()

def get_pending_games(limit=10):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM games_queue WHERE status = 'pending' ORDER BY row_number LIMIT ?",
        (limit,)
    ).fetchall()
    conn.close()
    return rows

def get_game_by_slug(slug):
    conn = get_conn()
    row = conn.execute("SELECT * FROM games_queue WHERE slug = ?", (slug,)).fetchone()
    conn.close()
    return row

def update_game_status(slug, status, **extra):
    conn = get_conn()
    sets = ["status = ?", "updated_at = datetime('now')"]
    vals = [status]
    if "error" not in extra and status not in ("failed", "error"):
        sets.append("error = NULL")
    for k, v in extra.items():
        sets.append(f"{k} = ?")
        vals.append(v)
    vals.append(slug)
    conn.execute(f"UPDATE games_queue SET {', '.join(sets)} WHERE slug = ?", vals)
    conn.commit()
    conn.close()

def log_batch(batch_date, slug, status, duration_sec=None, error=None):
    conn = get_conn()
    conn.execute("""
        INSERT INTO batch_log (batch_date, game_slug, status, duration_sec, error)
        VALUES (?, ?, ?, ?, ?)
    """, (batch_date, slug, status, duration_sec, error))
    conn.commit()
    conn.close()

def get_stats():
    conn = get_conn()
    today = date.today().isoformat()
    overall = conn.execute("""
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) as done,
            SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) as pending,
            SUM(CASE WHEN status = 'published' THEN 1 ELSE 0 END) as published,
            SUM(CASE WHEN status = 'exists' THEN 1 ELSE 0 END) as exists_local,
            SUM(CASE WHEN status IN ('failed', 'error') THEN 1 ELSE 0 END) as failed,
            SUM(CASE WHEN status IN ('mirror_verify_failed','skipped_unknown_family','skipped_iframe_embed') THEN 1 ELSE 0 END) as skipped,
            SUM(CASE WHEN status NOT IN ('done','pending','published','exists','failed','error','mirror_verify_failed','skipped_unknown_family') THEN 1 ELSE 0 END) as in_progress
        FROM games_queue
    """).fetchone()
    today_stats = conn.execute("""
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) as success,
            SUM(CASE WHEN status IN ('failed', 'error') THEN 1 ELSE 0 END) as failed,
            SUM(CASE WHEN status IN ('mirror_verify_failed','skipped_unknown_family','skipped_iframe_embed') THEN 1 ELSE 0 END) as skipped,
            SUM(CASE WHEN status NOT IN ('done','failed','error','mirror_verify_failed','skipped_unknown_family') THEN 1 ELSE 0 END) as in_progress
        FROM batch_log WHERE batch_date = ?
    """, (today,)).fetchone()
    daily = conn.execute("""
        SELECT batch_date,
            COUNT(*) as total,
            SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) as success,
            SUM(CASE WHEN status IN ('failed', 'error') THEN 1 ELSE 0 END) as failed
        FROM batch_log GROUP BY batch_date ORDER BY batch_date DESC LIMIT 14
    """).fetchall()
    conn.close()
    return {
        "overall": dict(overall) if overall else {},
        "today": dict(today_stats) if today_stats else {},
        "daily": [dict(r) for r in daily],
    }

def get_recent_activity(limit=20):
    conn = get_conn()
    rows = conn.execute("""
        SELECT slug, title, status, batch_date, error, updated_at
        FROM games_queue
        WHERE status NOT IN ('pending', 'published', 'exists')
        ORDER BY updated_at DESC LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def count_by_status():
    conn = get_conn()
    rows = conn.execute("SELECT status, COUNT(*) as count FROM games_queue GROUP BY status ORDER BY count DESC").fetchall()
    conn.close()
    return {r["status"]: r["count"] for r in rows}
