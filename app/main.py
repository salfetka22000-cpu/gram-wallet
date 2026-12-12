import asyncio
import hashlib
import hmac
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
import uvicorn
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont

from . import db
from .bot import run_polling


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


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
    secret_key = hmac.new(
        b"WebAppData", token.encode("utf-8"), hashlib.sha256
    ).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(status_code=401, detail="Invalid Telegram signature")

    try:
        auth_date = int(values.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid auth date")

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

    return {"id": telegram_id, "user": user}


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



def _font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


async def _check_image_bytes(check_id: str) -> bytes:
    row = await db.get_check(check_id)
    if not row:
        raise HTTPException(status_code=404, detail="Check not found")
    template = STATIC_DIR / "check_template.png"
    if not template.is_file():
        raise HTTPException(status_code=500, detail="Check image template is missing")
    image = Image.open(template).convert("RGB")
    draw = ImageDraw.Draw(image)
    w, h = image.size
    code = " ".join(check_id[i:i+4].upper() for i in range(0, min(len(check_id), 16), 4))
    amount = f"{row['amount']} Grams"
    user = await db.get_user(row["creator_id"])
    name = (user["display_name"] or "GRAM User")[:28]
    code_font = _font(max(18, int(w * .015)), True)
    amount_font = _font(max(48, int(w * .062)), True)
    name_font = _font(max(18, int(w * .020)), True)
    draw.text((int(w * .035), int(h * .045)), code, font=code_font, fill=(185, 218, 255))
    box = draw.textbbox((0, 0), amount, font=amount_font)
    draw.text(((w - (box[2] - box[0])) / 2, int(h * .62)), amount, font=amount_font, fill=(255, 255, 255))
    draw.text((int(w * .04), int(h * .925)), name, font=name_font, fill=(245, 250, 255))
    out = BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


app = FastAPI(title="GRAM Wallet", lifespan=lifespan)

# Serve files from app/static regardless of the process working directory.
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
        raise HTTPException(status_code=404, detail="send.html not found")
    return FileResponse(send_file)



@app.get("/chk-image/{check_id}")
async def check_image(check_id: str):
    data = await _check_image_bytes(check_id)
    return Response(content=data, media_type="image/png", headers={"Cache-Control": "public, max-age=300"})


@app.get("/chk/{check_id}", response_class=HTMLResponse)
async def check_page(check_id: str):
    row = await db.get_check(check_id)
    if not row:
        raise HTTPException(status_code=404, detail="Check not found")
    base = (os.getenv("PUBLIC_BASE_URL") or os.getenv("WEBAPP_URL") or "").rstrip("/")
    image_url = f"{base}/chk-image/{check_id}"
    amount = int(row["amount"])
    title = f"Чек на {amount} GRAM — GRAM Wallet"
    description = "Внутренний виртуальный чек GRAM Wallet. Не является переводом криптовалюты или чеком @wallet."
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    safe_desc = description.replace("&", "&amp;").replace('"', "&quot;")
    html = ("<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{safe_title}</title><meta property='og:type' content='website'>"
            "<meta property='og:site_name' content='с помощью GRAM Wallet'>"
            f"<meta property='og:title' content='{safe_title}'>"
            f"<meta property='og:description' content='{safe_desc}'>"
            f"<meta property='og:image' content='{image_url}'>"
            "<meta property='og:image:width' content='1280'><meta property='og:image:height' content='868'>"
            "<meta name='twitter:card' content='summary_large_image'></head>"
            f"<body style='font-family:Arial;background:#101318;color:white;text-align:center;padding:24px'>"
            f"<img src='{image_url}' style='max-width:100%;height:auto;border-radius:12px'>"
            f"<h2>{safe_title}</h2><p>{safe_desc}</p></body></html>")
    return HTMLResponse(html)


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


@app.get("/health")
async def health():
    return {"ok": True, "service": "GRAM Wallet"}


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
    )
