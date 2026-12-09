import os
from urllib.parse import urlparse
import asyncpg

_pool = None

def database_url():
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url

async def init_db():
    global _pool
    url = database_url()
    if not url:
        raise RuntimeError("DATABASE_URL is missing. Add a Railway PostgreSQL service and DATABASE_URL.")
    _pool = await asyncpg.create_pool(url, min_size=1, max_size=5)
    async with _pool.acquire() as c:
        await c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id BIGINT PRIMARY KEY,
            username TEXT,
            display_name TEXT NOT NULL DEFAULT 'GRAM User',
            balance BIGINT NOT NULL DEFAULT 0 CHECK (balance >= 0),
            language TEXT NOT NULL DEFAULT 'ru',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id BIGSERIAL PRIMARY KEY,
            telegram_id BIGINT NOT NULL REFERENCES users(telegram_id),
            amount BIGINT NOT NULL,
            title TEXT NOT NULL DEFAULT 'Операция',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS checks (
            id TEXT PRIMARY KEY,
            creator_id BIGINT NOT NULL REFERENCES users(telegram_id),
            amount BIGINT NOT NULL CHECK (amount > 0),
            language TEXT NOT NULL DEFAULT 'ru',
            banner_url TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            claimed_by BIGINT REFERENCES users(telegram_id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            claimed_at TIMESTAMPTZ
        );
        CREATE TABLE IF NOT EXISTS banners (
            telegram_id BIGINT NOT NULL REFERENCES users(telegram_id),
            amount BIGINT NOT NULL,
            url TEXT NOT NULL,
            PRIMARY KEY (telegram_id, amount)
        );
        """)

def pool():
    if _pool is None:
        raise RuntimeError("Database is not initialized")
    return _pool

async def ensure_user(tg_id: int, username: str | None, name: str):
    async with pool().acquire() as c:
        await c.execute("""
        INSERT INTO users(telegram_id, username, display_name)
        VALUES($1,$2,$3)
        ON CONFLICT(telegram_id) DO UPDATE SET username=EXCLUDED.username
        """, tg_id, username, name or "GRAM User")

async def get_user(tg_id: int):
    async with pool().acquire() as c:
        return await c.fetchrow("SELECT * FROM users WHERE telegram_id=$1", tg_id)

async def update_balance(tg_id: int, delta: int, title: str, allow_negative=False):
    async with pool().acquire() as c:
        async with c.transaction():
            row = await c.fetchrow("SELECT balance FROM users WHERE telegram_id=$1 FOR UPDATE", tg_id)
            if not row:
                raise ValueError("Сначала откройте бота командой /start.")
            new_balance = row["balance"] + delta
            if new_balance < 0 and not allow_negative:
                raise ValueError("Недостаточно GRAM на балансе.")
            await c.execute("UPDATE users SET balance=$2 WHERE telegram_id=$1", tg_id, new_balance)
            await c.execute("INSERT INTO transactions(telegram_id,amount,title) VALUES($1,$2,$3)", tg_id, delta, title)
            return new_balance

async def set_balance(tg_id: int, amount: int):
    async with pool().acquire() as c:
        async with c.transaction():
            await c.execute("UPDATE users SET balance=$2 WHERE telegram_id=$1", tg_id, amount)
            await c.execute("INSERT INTO transactions(telegram_id,amount,title) VALUES($1,$2,$3)", tg_id, amount, "Установка баланса (виртуально)")

async def transactions(tg_id: int):
    async with pool().acquire() as c:
        return await c.fetch("SELECT id,amount,title,created_at FROM transactions WHERE telegram_id=$1 ORDER BY id DESC", tg_id)

async def delete_transactions(tg_id: int, selector: str):
    async with pool().acquire() as c:
        async with c.transaction():
            if selector == "all":
                await c.execute("DELETE FROM transactions WHERE telegram_id=$1", tg_id)
                return
            if selector == "last":
                await c.execute("DELETE FROM transactions WHERE id=(SELECT id FROM transactions WHERE telegram_id=$1 ORDER BY id DESC LIMIT 1)", tg_id)
                return
            if selector.isdigit():
                await c.execute("DELETE FROM transactions WHERE id=$1 AND telegram_id=$2", int(selector), tg_id)
                return
            raise ValueError("Используйте /deltx <номер|last|all>.")

async def create_check(check_id: str, creator: int, amount: int, lang: str, banner: str | None):
    async with pool().acquire() as c:
        async with c.transaction():
            row = await c.fetchrow("SELECT balance FROM users WHERE telegram_id=$1 FOR UPDATE", creator)
            if not row:
                raise ValueError("Сначала откройте бота командой /start.")
            if row["balance"] < amount:
                raise ValueError("Недостаточно GRAM для создания чека.")
            await c.execute("UPDATE users SET balance=balance-$2 WHERE telegram_id=$1", creator, amount)
            await c.execute("INSERT INTO transactions(telegram_id,amount,title) VALUES($1,$2,$3)", creator, -amount, f"Резерв чека {check_id}")
            await c.execute("INSERT INTO checks(id,creator_id,amount,language,banner_url) VALUES($1,$2,$3,$4,$5)", check_id, creator, amount, lang, banner)

async def claim_check(check_id: str, claimer: int):
    async with pool().acquire() as c:
        async with c.transaction():
            check = await c.fetchrow("SELECT * FROM checks WHERE id=$1 FOR UPDATE", check_id)
            if not check or check["status"] != "open":
                return None
            if check["creator_id"] == claimer:
                raise ValueError("Нельзя получить собственный чек.")
            await c.execute("UPDATE checks SET status='claimed', claimed_by=$2, claimed_at=NOW() WHERE id=$1", check_id, claimer)
            await c.execute("UPDATE users SET balance=balance+$2 WHERE telegram_id=$1", claimer, check["amount"])
            await c.execute("INSERT INTO transactions(telegram_id,amount,title) VALUES($1,$2,$3)", claimer, check["amount"], f"Получен чек {check_id}")
            return check

async def set_language(tg_id: int, lang: str):
    async with pool().acquire() as c:
        await c.execute("UPDATE users SET language=$2 WHERE telegram_id=$1", tg_id, lang)

async def set_name(tg_id: int, name: str):
    async with pool().acquire() as c:
        await c.execute("UPDATE users SET display_name=$2 WHERE telegram_id=$1", tg_id, name)

async def set_banner(tg_id: int, amount: int, url: str):
    async with pool().acquire() as c:
        await c.execute("INSERT INTO banners(telegram_id,amount,url) VALUES($1,$2,$3) ON CONFLICT(telegram_id,amount) DO UPDATE SET url=EXCLUDED.url", tg_id, amount, url)

async def get_banner(tg_id: int, amount: int):
    async with pool().acquire() as c:
        return await c.fetchval("SELECT url FROM banners WHERE telegram_id=$1 AND amount=$2", tg_id, amount)

async def list_banners(tg_id: int):
    async with pool().acquire() as c:
        return await c.fetch("SELECT amount,url FROM banners WHERE telegram_id=$1 ORDER BY amount", tg_id)

async def del_banner(tg_id: int, amount: int):
    async with pool().acquire() as c:
        await c.execute("DELETE FROM banners WHERE telegram_id=$1 AND amount=$2", tg_id, amount)
