"""阵容库迁移、SQLite 查询和本地评分。"""
from __future__ import annotations

import json
import os
import sqlite3

from .paths import DATA, FROZEN, INSTALL_DIR


DLC_CUTOFF_UTC = "2026-11-30 08:00:00"  # 北京时间 2026-11-30 16:00
PRE_DLC = "DLC 前仅供参考"
READY_STATES = "('ready','approved')"


def database_path() -> str:
    override = os.environ.get("WEISHU_RECOMMEND_DB")
    if override:
        return os.path.abspath(override)
    if FROZEN:
        external = os.path.join(INSTALL_DIR, "recommendations.sqlite")
        if os.path.isfile(external):
            return external
    return os.path.join(DATA, "recommendations.sqlite")


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or database_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS videos (
            url TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL DEFAULT '',
            discovered_at TEXT NOT NULL,
            query TEXT NOT NULL DEFAULT '',
            transcript TEXT NOT NULL DEFAULT '',
            transcript_hash TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'discovered',
            error TEXT NOT NULL DEFAULT '',
            uploader TEXT NOT NULL DEFAULT '',
            uploader_id TEXT NOT NULL DEFAULT '',
            follower_count INTEGER NOT NULL DEFAULT 0,
            view_count INTEGER NOT NULL DEFAULT 0,
            duration REAL NOT NULL DEFAULT 0,
            research_notes TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS lineups (
            id INTEGER PRIMARY KEY,
            video_url TEXT NOT NULL REFERENCES videos(url),
            variant INTEGER NOT NULL DEFAULT 0,
            title TEXT NOT NULL,
            operator_ids TEXT NOT NULL,
            core_ids TEXT NOT NULL,
            alternative_ids TEXT NOT NULL,
            target_bonds TEXT NOT NULL,
            equipment TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            evidence TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'draft',
            extracted_at TEXT NOT NULL,
            required_bonds TEXT NOT NULL DEFAULT '[]',
            stacking_bonds TEXT NOT NULL DEFAULT '[]',
            stacker_ids TEXT NOT NULL DEFAULT '[]',
            finisher_ids TEXT NOT NULL DEFAULT '[]',
            UNIQUE(video_url, variant)
        );
        CREATE TABLE IF NOT EXISTS lineup_ratings (
            lineup_id INTEGER NOT NULL REFERENCES lineups(id) ON DELETE CASCADE,
            reviewer TEXT NOT NULL,
            score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),
            comment TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(lineup_id, reviewer)
        );
        CREATE INDEX IF NOT EXISTS idx_lineups_status ON lineups(status);
    """)
    video_columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)")}
    for column, definition in {
        "uploader": "TEXT NOT NULL DEFAULT ''",
        "uploader_id": "TEXT NOT NULL DEFAULT ''",
        "follower_count": "INTEGER NOT NULL DEFAULT 0",
        "view_count": "INTEGER NOT NULL DEFAULT 0",
        "duration": "REAL NOT NULL DEFAULT 0",
        "research_notes": "TEXT NOT NULL DEFAULT '[]'",
        "discovery_score": "INTEGER NOT NULL DEFAULT 0",
        "content_format": "TEXT NOT NULL DEFAULT ''",
        "version_label": "TEXT NOT NULL DEFAULT ''",
        "cover_jpeg": "BLOB",
    }.items():
        if column not in video_columns:
            conn.execute(f"ALTER TABLE videos ADD COLUMN {column} {definition}")
    lineup_columns = {row[1] for row in conn.execute("PRAGMA table_info(lineups)")}
    for column, definition in {
        "opening_strategy": "TEXT NOT NULL DEFAULT ''",
        "lineup_name": "TEXT NOT NULL DEFAULT ''",
    }.items():
        if column not in lineup_columns:
            conn.execute(f"ALTER TABLE lineups ADD COLUMN {column} {definition}")
    for column in ("required_bonds", "stacking_bonds", "stacker_ids", "finisher_ids"):
        if column not in lineup_columns:
            conn.execute(f"ALTER TABLE lineups ADD COLUMN {column} TEXT NOT NULL DEFAULT '[]'")
            if column == "required_bonds":
                conn.execute("""UPDATE lineups SET required_bonds=target_bonds
                                WHERE target_bonds!='[]'""")
    if "version_label" not in lineup_columns:
        conn.execute("ALTER TABLE lineups ADD COLUMN version_label TEXT NOT NULL DEFAULT ''")
    if "preview_jpeg" not in lineup_columns:
        conn.execute("ALTER TABLE lineups ADD COLUMN preview_jpeg BLOB")
    tag_versions(conn)
    conn.commit()
    return conn


def tag_versions(conn: sqlite3.Connection) -> None:
    """旧视频即使在 DLC 后重跑，也保留它原有的版本标记。"""
    conn.execute("""
        UPDATE videos SET version_label=?
        WHERE version_label='' AND (
            COALESCE(datetime(discovered_at), '') < ? OR
            COALESCE(datetime(NULLIF(published_at,'')), ?) < ?
        )
    """, (PRE_DLC, DLC_CUTOFF_UTC, DLC_CUTOFF_UTC, DLC_CUTOFF_UTC))
    conn.execute("""
        UPDATE lineups SET version_label=?
        WHERE version_label='' AND (
            COALESCE(datetime(extracted_at), '') < ? OR
            video_url IN (SELECT url FROM videos WHERE version_label=?)
        )
    """, (PRE_DLC, DLC_CUTOFF_UTC, PRE_DLC))


def guide_sources(limit: int = 8, path: str | None = None) -> list[dict]:
    """没有完整名单的攻略也能查阅，和可筛选阵容分开展示。"""
    path = path or database_path()
    if not os.path.isfile(path):
        return []
    with connect(path) as conn:
        rows = conn.execute(f"""
            SELECT url,title,uploader,published_at,content_format,version_label,
                   description,research_notes,cover_jpeg
            FROM videos v WHERE (research_notes NOT IN ('', '[]')
                                OR (v.status='reference' AND description<>''))
              AND NOT EXISTS (SELECT 1 FROM lineups l
                              WHERE l.video_url=v.url AND status IN {READY_STATES})
            ORDER BY discovery_score DESC, published_at DESC LIMIT ?
        """, (limit,)).fetchall()
    conn.close()
    return [dict(row, research_notes=_json_list(row["research_notes"])) for row in rows]


def _json_list(value: str) -> list:
    try:
        result = json.loads(value)
        return result if isinstance(result, list) else []
    except (TypeError, ValueError):
        return []


def load_candidates(path: str | None = None) -> list[dict]:
    path = path or database_path()
    if not os.path.isfile(path):
        return []
    conn = connect(path)
    try:
        columns = {item[1] for item in conn.execute("PRAGMA table_info(videos)")}
        source_fields = (", v.uploader, v.follower_count, v.published_at"
                         if {"uploader", "follower_count", "published_at"} <= columns
                         else ", '' AS uploader, 0 AS follower_count, '' AS published_at")
        rows = conn.execute(f"""
            SELECT l.*, v.title AS video_title, COALESCE(r.n,0) AS rating_count,
                   COALESCE(r.average,0) AS rating_average, v.research_notes,
                   COALESCE(l.preview_jpeg, v.cover_jpeg) AS display_jpeg
                   {source_fields} FROM lineups l
            JOIN videos v ON v.url = l.video_url
            LEFT JOIN (SELECT lineup_id, COUNT(*) AS n, AVG(score) AS average
                       FROM lineup_ratings GROUP BY lineup_id) r ON r.lineup_id=l.id
            WHERE l.status IN {READY_STATES}
        """).fetchall()
    finally:
        conn.close()
    fields = ("operator_ids", "core_ids", "alternative_ids", "target_bonds", "required_bonds",
              "stacking_bonds", "stacker_ids", "finisher_ids", "equipment", "evidence", "research_notes")
    return [dict(row, **{field: _json_list(row[field]) for field in fields}) for row in rows]


def rate_lineup(lineup_id: int, reviewer: str, score: int, comment: str = "",
                path: str | None = None) -> None:
    reviewer = reviewer.strip()
    if not reviewer or len(reviewer) > 40 or not 1 <= score <= 5:
        raise ValueError("评分需为 1～5 分，并填写不超过 40 字的玩家标识")
    conn = connect(path)
    try:
        if not conn.execute(f"SELECT 1 FROM lineups WHERE id=? AND status IN {READY_STATES}",
                            (lineup_id,)).fetchone():
            raise ValueError("只能评价已入库阵容")
        conn.execute("""INSERT INTO lineup_ratings(lineup_id,reviewer,score,comment)
                        VALUES (?,?,?,?) ON CONFLICT(lineup_id,reviewer) DO UPDATE SET
                        score=excluded.score, comment=excluded.comment,
                        updated_at=CURRENT_TIMESTAMP""",
                     (lineup_id, reviewer, score, comment.strip()[:500]))
        conn.commit()
    finally:
        conn.close()
