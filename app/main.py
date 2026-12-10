import asyncio
import hashlib
import hmac
import json
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from . import db
from .bot import run_polling


def validate_telegram_init_data(init_data: str) -> dict:
    """Validate Telegram Mini App initData using the bot token."""
    token = os.getenv("BOT_TOKEN", "")
    if not token:
        raise HTTPException(status_code=500, detail="BOT_TOKEN is not configured")
    if not init_data:
        raise HTTPException(status_code=401, detail="Open this app from Telegram")

    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = values.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=401, detail="Missing Telegram signature")

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(values.items())
    )
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(status_code=401, detail="Invalid Telegram signature")

    try:
        auth_date = int(values.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid auth date")

    if auth_date <= 0 or time.time() - auth_date > 86400 or auth_date > time.time() + 60:
        raise HTTPException(status_code=401, detail="Telegram session expired; reopen the app")

    try:
        user = json.loads(values.get("user", "{}"))
        telegram_id = int(user["id"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Telegram user data is missing")

    return {"id": telegram_id, "user": user}


async def authorized_user(authorization: str | None):
    # Telegram's official WebApp initData is sent as a Bearer token.
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(status_code=401, detail="Open GRAM Wallet inside Telegram")
    auth = validate_telegram_init_data(authorization[4:])
    u = auth["user"]
    full_name = " ".join(
        part for part in [u.get("first_name", ""), u.get("last_name", "")] if part
    ).strip() or "GRAM User"
    await db.ensure_user(auth["id"], u.get("username"), full_name)
    return auth


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()
    task = asyncio.create_task(run_polling())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="GRAM Wallet", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/")
async def home():
    return FileResponse("app/static/index.html")


@app.get("/api/me")
async def me(authorization: str | None = Header(default=None)):
    auth = await authorized_user(authorization)
    row = await db.get_user(auth["id"])
    return {
        "balance": row["balance"],
        "name": row["display_name"],
        "username": row["username"],
    }


@app.get("/api/transactions")
async def get_transactions(authorization: str | None = Header(default=None)):
    auth = await authorized_user(authorization)
    rows = await db.transactions(auth["id"])
    return [
        {
            "id": row["id"],
            "amount": row["amount"],
            "title": row["title"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows[:100]
    ]


@app.get("/health")
async def health():
    return {"ok": True, "service": "GRAM Wallet"}


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
