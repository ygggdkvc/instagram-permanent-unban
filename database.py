import os
from pathlib import Path
import aiosqlite
from datetime import datetime, timezone

DB_PATH = os.getenv("DB_PATH", "bot.db")
Path(DB_PATH).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_approval',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(telegram_id) REFERENCES users(telegram_id)
        )""")
        await db.commit()

async def add_user(telegram_id, username):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users(telegram_id, username, status, created_at) VALUES(?,?,?,?)",
            (telegram_id, username, "pending", now())
        )
        await db.execute("UPDATE users SET username=? WHERE telegram_id=?", (username, telegram_id))
        await db.commit()

async def get_user(telegram_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,))
        row = await cur.fetchone()
        return dict(row) if row else None

async def set_user_status(telegram_id, status):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET status=? WHERE telegram_id=?", (status, telegram_id))
        await db.commit()

async def create_case(telegram_id, username):
    stamp = now()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO cases(telegram_id, username, status, created_at, updated_at) VALUES(?,?,?,?,?)",
            (telegram_id, username, "pending_approval", stamp, stamp)
        )
        await db.commit()
        return cur.lastrowid

async def get_case(case_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM cases WHERE id=?", (case_id,))
        row = await cur.fetchone()
        return dict(row) if row else None

async def get_user_open_case(telegram_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cases WHERE telegram_id=? AND status NOT IN ('restored','closed') ORDER BY id DESC LIMIT 1",
            (telegram_id,)
        )
        row = await cur.fetchone()
        return dict(row) if row else None

async def list_open_cases():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cases WHERE status NOT IN ('restored','closed') ORDER BY id DESC"
        )
        rows = await cur.fetchall()
        return [dict(row) for row in rows]

async def update_case(case_id, status):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE cases SET status=?, updated_at=? WHERE id=?", (status, now(), case_id))
        await db.commit()

async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        async def count(query):
            cur = await db.execute(query)
            row = await cur.fetchone()
            return row[0]
        return {
            "users": await count("SELECT COUNT(*) FROM users"),
            "cases": await count("SELECT COUNT(*) FROM cases"),
            "open_cases": await count("SELECT COUNT(*) FROM cases WHERE status NOT IN ('restored','closed')"),
            "restored": await count("SELECT COUNT(*) FROM cases WHERE status='restored'")
        }
