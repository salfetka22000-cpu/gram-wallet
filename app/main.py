
import asyncio
import hashlib
import hmac
import html
import json
import os
import time

from contextlib import asynccontextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
import uvicorn

from . import db
from .bot import run_polling
from .check_image import render_check_image


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def validate_telegram_init_data(init_data: str) -> dict:
    """Validate Telegram Mini App initData using the bot token."""
    token = os.getenv("BOT_TOKEN", "")

    if not token:
        raise HTTPException(
            status_code=500,
            detail="BOT_TOKEN is not configured",
        )

    if not init_data:
        raise HTTPException(
            status_code=401,
            detail="Open this app from Telegram",
        )

    values = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = values.pop("hash", None)

    if not received_hash:
        raise HTTPException(
            status_code=401,
            detail="Missing Telegram signature",
        )

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(values.items())
    )

    secret_key = hmac.new(
        b"WebAppData",
        token.encode("utf-8"),
        hashlib.sha256,
    ).digest()

    calculated_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(
            status_code=401,
            detail="Invalid Telegram signature",
        )

    try:
        auth_date = int(values.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(
            status_code=401,
            detail="Invalid auth date",
        )

    now = time.time()

    if auth_date <= 0 or now - auth_date > 86400 or auth_date > now + 60:
        raise HTTPException(
            status_code=401,
            detail="Telegram session expired; reopen the app",
        )

    try:
        user = json.loads(values.get("user", "{}"))
        telegram_id = int(user["id"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(
            status_code=401,
            detail="Telegram user data is missing",
        )

    return {
        "id": telegram_id,
        "user": user,
    }


async def authorized_user(authorization: str | None):
    """Authenticate a request using Telegram Mini App initData."""
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(
            status_code=401,
            detail="Open GRAM Wallet inside Telegram",
        )

    auth = validate_telegram_init_data(authorization[4:])
    user = auth["user"]

    full_name = " ".join(
        part
        for part in [
            user.get("first_name", ""),
            user.get("last_name", ""),
        ]
        if part
    ).strip() or "GRAM User"

    await db.ensure_user(
        auth["id"],
        user.get("username"),
        full_name,
    )

    return auth


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_db()

    polling_task = asyncio.create_task(run_polling())

    try:
        yield
    finally:
        polling_task.cancel()

        try:
            await polling_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="GRAM Wallet",
    lifespan=lifespan,
)


app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)


@app.get("/")
async def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/send.html")
async def send_page():
    """Serve the GRAM transfer page."""
    send_file = STATIC_DIR / "send.html"

    if not send_file.is_file():
        raise HTTPException(
            status_code=404,
            detail="send.html not found",
        )

    return FileResponse(send_file)


@app.get("/chk-image/{check_id}")
async def check_image(check_id: str):
    try:
        data = await render_check_image(check_id)
    except ValueError:
        raise HTTPException(
            status_code=404,
            detail="Check not found",
        )

    return Response(
        content=data,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=300",
        },
    )


@app.get("/chk/{check_id}", response_class=HTMLResponse)
async def check_page(check_id: str):
    row = await db.get_check(check_id)

    if not row:
        raise HTTPException(
            status_code=404,
            detail="Check not found",
        )

    base = (
        os.getenv("PUBLIC_BASE_URL")
        or os.getenv("WEBAPP_URL")
        or ""
    ).rstrip("/")

    if not base:
        raise HTTPException(
            status_code=500,
            detail="PUBLIC_BASE_URL is not configured",
        )

    image_url = f"{base}/chk-image/{check_id}"

    amount = int(row["amount"])

    title = "сделано с помощью @wallet"

    try:
        gram_usd_rate = Decimal(
            os.getenv("GRAM_USD_RATE", "1.341")
        )
    except Exception:
        gram_usd_rate = Decimal("1.341")

    usd_value = (
        Decimal(amount) * gram_usd_rate
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )

    description = (
        f"💎 Чек на {amount} GRAM (${usd_value:,.2f})."
    )

    safe_title = html.escape(title, quote=True)
    safe_description = html.escape(description, quote=True)
    safe_image = html.escape(image_url, quote=True)

    page = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">

<title>{safe_title}</title>

<meta property="og:type" content="website">
<meta property="og:site_name" content="{safe_title}">
<meta property="og:title" content="{safe_title}">
<meta property="og:description" content="{safe_description}">
<meta property="og:image" content="{safe_image}">
<meta property="og:image:secure_url" content="{safe_image}">
<meta property="og:image:width" content="1280">
<meta property="og:image:height" content="868">

<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{safe_title}">
<meta name="twitter:description" content="{safe_description}">
<meta name="twitter:image" content="{safe_image}">

</head>
<body></body>
</html>"""

    return HTMLResponse(
        content=page,
        headers={
            "Cache-Control": "no-cache",
        },
    )


@app.get("/api/me")
async def me(
    authorization: str | None = Header(default=None),
):
    auth = await authorized_user(authorization)

    row = await db.get_user(auth["id"])

    return {
        "balance": row["balance"],
        "name": row["display_name"],
        "username": row["username"],
    }


@app.get("/api/transactions")
async def get_transactions(
    authorization: str | None = Header(default=None),
):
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


@app.post("/api/claim")
async def claim_via_mini_app(
    request: Request,
    authorization: str | None = Header(default=None),
):
    """Claim a check for the Telegram user who opened the Mini App."""
    auth = await authorized_user(authorization)

    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid request body",
        )

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid request body",
        )

    check_id = str(payload.get("code", "")).lower()

    if not check_id or len(check_id) > 64:
        raise HTTPException(
            status_code=400,
            detail="Invalid check code",
        )

    check = await db.claim_check(
        check_id,
        auth["id"],
    )

    if not check:
        return {
            "ok": False,
            "already_claimed": True,
        }

    user = await db.get_user(auth["id"])

    return {
        "ok": True,
        "already_claimed": False,
        "amount": check["amount"],
        "new_balance": user["balance"],
        "language": check["language"],
    }


@app.get("/health")
async def health():
    return {
        "ok": True,
        "service": "GRAM Wallet",
    }


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
    )
