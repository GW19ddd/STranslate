import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "stranslate-linux"
DB_PATH = DATA_DIR / "history.db"


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            source_lang TEXT NOT NULL,
            target_lang TEXT NOT NULL,
            source_text TEXT NOT NULL,
            translated_text TEXT NOT NULL,
            backend TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def add(source_lang, target_lang, source_text, translated_text, backend):
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO history
                (created_at, source_lang, target_lang, source_text, translated_text, backend)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                source_lang,
                target_lang,
                source_text,
                translated_text,
                backend,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def recent(limit=100):
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT created_at, source_lang, target_lang, source_text, translated_text, backend
            FROM history
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def clear():
    conn = connect()
    try:
        conn.execute("DELETE FROM history")
        conn.commit()
    finally:
        conn.close()
