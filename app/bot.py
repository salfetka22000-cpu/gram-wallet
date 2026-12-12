import os, re, uuid, io, secrets, string
from PIL import Image, ImageDraw, ImageFont
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from . import db

bot = Bot(
    token=os.environ["BOT_TOKEN"],
    default=DefaultBotProperties(parse_mode="HTML"),
)
dp = Dispatcher()

CHECK_TEMPLATE = os.path.join(os.path.dirname(__file__), "static", "check_template.png")

def _font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()

def _make_check_image(amount: int, display_name: str, check_ref: str) -> bytes:
    image = Image.open(CHECK_TEMPLATE).convert("RGB")
    draw = ImageDraw.Draw(image)

    # Unique internal check reference (not a blockchain wallet address).
    code = " ".join(check_ref[i:i+4] for i in range(0, len(check_ref), 4))
    code_font = _font(17, bold=True)
    draw.text((43, 38), code, font=code_font, fill=(177, 211, 245))

    number_text = f"{amount:,}".replace(",", " ")
    suffix_text = " Grams"
    amount_font = _font(76, bold=True)
    number_box = draw.textbbox((0, 0), number_text, font=amount_font)
    suffix_box = draw.textbbox((0, 0), suffix_text, font=amount_font)
    total_width = (number_box[2] - number_box[0]) + (suffix_box[2] - suffix_box[0])
    x = (image.width - total_width) // 2
    y = 535
    # White amount and cyan "Grams", matching the supplied reference card.
    draw.text((x, y), number_text, font=amount_font, fill=(255, 255, 255), stroke_width=0)
    draw.text((x + number_box[2] - number_box[0], y), suffix_text, font=amount_font, fill=(91, 190, 255), stroke_width=0)

    name = (display_name or "GRAM USER").strip().upper()[:28]
    name_font = _font(25, bold=True)
    draw.text((50, 807), name, font=name_font, fill=(235, 246, 255))

    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()

def _new_check_reference() -> str:
    alphabet = string.ascii_uppercase + "23456789"
    return "".join(secrets.choice(alphabet) for _ in range(20))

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
        "Чеки резервируют сумму с баланса автора; первый другой пользователь, нажавший «Получить», получает её."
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

@dp.message(Command("check"))
async def check(m: Message):
    await register(m)
    p = (m.text or "").split()
    check_id = _new_check_reference()
    try:
        if len(p) not in (2, 3):
            raise ValueError("Использование: /check <сумма> [ru|en]")
        n = amount_int(p[1])
        user = await db.get_user(m.from_user.id)
        lang = p[2].lower() if len(p) == 3 else user["language"]
        if lang not in ("ru", "en"):
            raise ValueError("Язык должен быть ru или en.")

        # Reserve the virtual GRAM before publishing the claimable check.
        await db.create_check(check_id, m.from_user.id, n, lang, None)
        sender_name = user["display_name"] or m.from_user.full_name
        image_bytes = _make_check_image(n, sender_name, check_id)
        photo = BufferedInputFile(image_bytes, filename=f"gram-check-{check_id}.png")

        if lang == "ru":
            caption = (
                "🟠 <b>С помощью GRAM Wallet</b>\n\n"
                f"💎 <b>Чек на {n:,} GRAM.</b>".replace(",", " ") + "\n"
                "Внутренний чек виртуального баланса GRAM Wallet."
            )
            button = f"Получить {n:,} GRAM".replace(",", " ")
        else:
            caption = (
                "🟠 <b>Powered by GRAM Wallet</b>\n\n"
                f"💎 <b>Check for {n:,} GRAM.</b>".replace(",", " ") + "\n"
                "Internal GRAM Wallet virtual-balance check."
            )
            button = f"Claim {n:,} GRAM".replace(",", " ")

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=button, callback_data=f"claim:{check_id}")
        ]])
        try:
            await m.answer_photo(photo=photo, caption=caption, reply_markup=kb)
        except Exception:
            await db.cancel_check(check_id)
            raise
    except ValueError as e:
        await m.answer(str(e))
    except Exception:
        await m.answer("Не удалось отправить чек. Резерв суммы отменён; попробуйте ещё раз.")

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
