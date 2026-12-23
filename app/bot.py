import os, re, uuid
from decimal import Decimal, ROUND_HALF_UP
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, LinkPreviewOptions, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from . import db
from .check_image import render_check_image

bot = Bot(
    token=os.environ["BOT_TOKEN"],
    default=DefaultBotProperties(parse_mode="HTML"),
)
dp = Dispatcher()

def amount_int(raw):
    if not re.fullmatch(r"\d+", raw):
        raise ValueError("Сумма должна быть целым положительным числом.")
    n = int(raw)
    if n <= 0 or n > 10_000_000:
        raise ValueError("Сумма должна быть от 1 до 10 000 000 GRAM.")
    return n

async def register(message: Message):
    u = message.from_user
    await db.ensure_user(u.id, u.username, u.full_name)

@dp.message(CommandStart())
async def start(m: Message):
    await register(m)
    row = await db.get_user(m.from_user.id)
    url = os.getenv("WEBAPP_URL")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👛 Открыть кошелёк", web_app=WebAppInfo(url=url))]]) if url else None
    await m.answer(f"👛 <b>GRAM Wallet</b>\n\nБаланс: <b>{row['balance']} GRAM</b>\n\nВиртуальные GRAM — внутренняя игровая единица, не криптовалюта и не имеют денежной стоимости.", reply_markup=kb)

@dp.message(Command("help"))
async def help_cmd(m: Message):
    await register(m)
    await m.answer(
        "📌 <b>Команды GRAM Wallet</b>\n"
        "/check &lt;сумма&gt; [en/ru] — создать чек в группе или личке\n"
        "/setlang &lt;ru|en&gt; — язык чеков\n"
        "/setbalance &lt;сумма&gt; — установить свой виртуальный баланс\n"
        "/addtx &lt;+/-сумма&gt; [название] — изменить баланс и добавить операцию\n"
        "/deltx &lt;номер|last|all&gt; — удалить запись из истории\n"
        "/txs — история операций\n"
        "/setname &lt;имя&gt; — имя на чеках\n\n"
        "Чеки резервируют сумму с баланса автора; получить чек может любой пользователь, включая автора. Первый нажавший получает сумму."
    )

@dp.message(Command("setlang"))
async def setlang(m: Message):
    await register(m)
    p=m.text.split()
    if len(p)!=2 or p[1] not in ("ru","en"):
        return await m.answer("Использование: /setlang ru или /setlang en")
    await db.set_language(m.from_user.id,p[1]); await m.answer("Язык чеков обновлён.")

@dp.message(Command("setbalance"))
async def setbalance(m: Message):
    await register(m)
    p=m.text.split()
    try:
        if len(p)!=2: raise ValueError("Использование: /setbalance <сумма>")
        n=amount_int(p[1]); await db.set_balance(m.from_user.id,n)
        saved = await db.get_user(m.from_user.id)
        await m.answer(
            f"Баланс в базе установлен: <b>{saved['balance']} GRAM</b>.\n"
            "Откройте мини-приложение заново, чтобы увидеть обновление."
        )
    except ValueError as e: await m.answer(str(e))

@dp.message(Command("addtx"))
async def addtx(m: Message):
    await register(m)
    p=m.text.split(maxsplit=1)
    try:
        if len(p)<2: raise ValueError("Использование: /addtx +50 Название")
        parts=p[1].split(maxsplit=1); raw=parts[0]
        if not re.fullmatch(r"[+-]\d+",raw): raise ValueError("Укажите сумму со знаком, например +50 или -20.")
        n=int(raw); 
        if n==0 or abs(n)>10_000_000: raise ValueError("Недопустимая сумма.")
        bal=await db.update_balance(m.from_user.id,n,parts[1] if len(parts)>1 else "Ручная операция")
        await m.answer(f"Операция добавлена. Баланс: <b>{bal} GRAM</b>.")
    except ValueError as e: await m.answer(str(e))

@dp.message(Command("txs"))
async def txs(m: Message):
    await register(m); rows=await db.transactions(m.from_user.id)
    if not rows: return await m.answer("История пока пуста.")
    lines=["📊 <b>Ваши операции</b>"]
    for i,r in enumerate(rows[:50],1):
        sign="+" if r["amount"]>0 else ""
        lines.append(f"{i}. #{r['id']}  {sign}{r['amount']} GRAM — {r['title']}")
    await m.answer("\n".join(lines))

@dp.message(Command("deltx"))
async def deltx(m: Message):
    await register(m); p=m.text.split()
    try:
        if len(p)!=2: raise ValueError("Использование: /deltx <номер|last|all>")
        await db.delete_transactions(m.from_user.id,p[1]); await m.answer("Записи удалены из истории.")
    except ValueError as e: await m.answer(str(e))

@dp.message(Command("setname"))
async def setname(m: Message):
    await register(m); p=m.text.split(maxsplit=1)
    if len(p)!=2 or len(p[1])>40: return await m.answer("Использование: /setname <имя до 40 символов>")
    await db.set_name(m.from_user.id,p[1]); await m.answer("Имя на чеках обновлено.")

@dp.business_message(Command("check"))
@dp.message(Command("check"))
async def check(m: Message):
    await register(m)
    p = (m.text or "").split()
    try:
        if len(p) not in (2, 3):
            raise ValueError("Использование: /check <сумма> [ru|en]")
        n = amount_int(p[1])
        user = await db.get_user(m.from_user.id)
        lang = p[2].lower() if len(p) == 3 else user["language"]
        if lang not in ("ru", "en"):
            raise ValueError("Язык должен быть ru или en.")
        check_id = uuid.uuid4().hex[:12]
        await db.create_check(check_id, m.from_user.id, n, lang, None)
        button = f"Получить {n} GRAM" if lang == "ru" else f"Claim {n} GRAM"
        public_base = (os.getenv("PUBLIC_BASE_URL") or os.getenv("WEBAPP_URL") or "").rstrip("/")
        if not public_base:
            raise ValueError("Добавьте WEBAPP_URL в Railway Variables.")
        check_url = f"{public_base}/chk/{check_id}?v={check_id}"
        bot_username = (os.getenv("BOT_USERNAME") or "").lstrip("@")
        mini_app_short_name = (os.getenv("MINI_APP_SHORT_NAME") or "").strip("/")
        # Open the Telegram Mini App directly. If MINI_APP_SHORT_NAME is set,
        # use that named app; otherwise use the bot's configured Main Mini App.
        # The startapp payload is read by index.html and triggers the server-side
        # /api/claim flow after Telegram initData has been verified.
        if bot_username:
            app_path = f"/{mini_app_short_name}" if mini_app_short_name else ""
            claim_url = f"https://t.me/{bot_username}{app_path}?startapp=chk_{check_id}"
            claim_button = InlineKeyboardButton(text=button, url=claim_url)
        else:
            # Fallback for setups without BOT_USERNAME. This Web App button
            # opens the wallet home page with the same one-time claim code.
            claim_button = InlineKeyboardButton(
                text=button,
                web_app=WebAppInfo(url=f"{public_base}/?claim={check_id}"),
            )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            claim_button
        ]])
        # Display the same configurable estimate used by the wallet UI.
        # Set GRAM_USD_RATE in Railway Variables to change the displayed rate.
        try:
            gram_usd_rate = Decimal(os.getenv("GRAM_USD_RATE", "1.341"))
        except Exception:
            gram_usd_rate = Decimal("1.341")
        usd_value = (Decimal(n) * gram_usd_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        message_text = f'<a href="{check_url}">\u2063</a>💎 <b>Чек на {n} GRAM (${usd_value:,.2f}).</b>'
        await m.answer(
            message_text,
            reply_markup=kb,
            link_preview_options=LinkPreviewOptions(
                url=check_url,
                prefer_large_media=True,
                show_above_text=True,
            ),
        )
    except ValueError as e:
        await m.answer(str(e))

@dp.callback_query(F.data.startswith("claim:"))
async def claim(c: CallbackQuery):
    await db.ensure_user(c.from_user.id, c.from_user.username, c.from_user.full_name)
    check_id = c.data.split(":", 1)[1]
    try:
        row = await db.claim_check(check_id, c.from_user.id)
        if not row:
            await c.answer("Этот чек уже получен или недействителен.", show_alert=True)
            return

        amount = row["amount"]
        await c.answer(f"Получено: {amount} GRAM!")
        # Сохраняем видимый статус чека в сообщении для всех участников чата.
        claimed_label = f"Получено: {amount} GRAM" if row["language"] == "ru" else f"Claimed: {amount} GRAM"
        claimed_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=claimed_label, callback_data="claimed")
        ]])
        try:
            await c.message.edit_reply_markup(reply_markup=claimed_kb)
        except Exception:
            pass
    except ValueError as e:
        await c.answer(str(e), show_alert=True)

@dp.callback_query(F.data == "claimed")
async def already_claimed(c: CallbackQuery):
    await c.answer("Этот чек уже получен.", show_alert=True)

async def run_polling():
    await dp.start_polling(bot)
