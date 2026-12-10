import os, re, uuid
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from . import db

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
        "/setbanner &lt;сумма&gt; — ответьте этой командой на GIF/анимацию\n"
        "/banners — список баннеров\n"
        "/delbanner &lt;сумма&gt; — удалить баннер\n"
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
        await m.answer(f"Баланс установлен: <b>{n} GRAM</b> (виртуально).")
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

@dp.message(Command("setbanner"))
async def setbanner(m: Message):
    await register(m); p=m.text.split()
    if len(p)!=2: return await m.answer("Ответьте командой /setbanner <сумма> на GIF или анимацию.")
    try: n=amount_int(p[1])
    except ValueError as e: return await m.answer(str(e))
    if not m.reply_to_message: return await m.answer("Нужно ответить этой командой на GIF/анимацию.")
    media=m.reply_to_message.animation
    if not media: return await m.answer("В сообщении-ответе не найдена GIF-анимация.")
    url=f"tgfile:{media.file_id}"
    await db.set_banner(m.from_user.id,n,url); await m.answer(f"Баннер для чека {n} GRAM сохранён.")

@dp.message(Command("banners"))
async def banners(m: Message):
    await register(m); rows=await db.list_banners(m.from_user.id)
    await m.answer("🎞 Ваши баннеры:\n" + ("\n".join(f"• {r['amount']} GRAM" for r in rows) if rows else "Пока нет баннеров."))

@dp.message(Command("delbanner"))
async def delbanner(m: Message):
    await register(m); p=m.text.split()
    if len(p)!=2: return await m.answer("Использование: /delbanner <сумма>")
    try: n=amount_int(p[1])
    except ValueError as e: return await m.answer(str(e))
    await db.del_banner(m.from_user.id,n); await m.answer("Баннер удалён.")

@dp.message(Command("check"))
async def check(m: Message):
    await register(m)
    p=m.text.split()
    try:
        if len(p)<2 or len(p)>3: raise ValueError("Использование: /check <сумма> [ru|en]")
        n=amount_int(p[1]); lang=p[2] if len(p)==3 else (await db.get_user(m.from_user.id))["language"]
        if lang not in ("ru","en"): raise ValueError("Язык должен быть ru или en.")
        check_id=uuid.uuid4().hex[:10]
        banner=await db.get_banner(m.from_user.id,n)
        await db.create_check(check_id,m.from_user.id,n,lang,banner)
        label=f"🎁 Чек на {n} GRAM" if lang=="ru" else f"🎁 A check for {n} GRAM"
        button="🎁 Получить" if lang=="ru" else "🎁 Claim"
        kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=button,callback_data=f"claim:{check_id}")]])
        caption=f"{label}\nОтправитель: {m.from_user.full_name}\n\nПервый участник, нажавший кнопку, получит виртуальные GRAM." if lang=="ru" else f"{label}\nFrom: {m.from_user.full_name}\n\nThe first participant to press the button receives virtual GRAM."
        if banner and banner.startswith("tgfile:"):
            await bot.send_animation(m.chat.id,banner.split(":",1)[1],caption=caption,reply_markup=kb)
        else:
            await m.answer(caption,reply_markup=kb)
    except ValueError as e: await m.answer(str(e))

@dp.callback_query(F.data.startswith("claim:"))
async def claim(c: CallbackQuery):
    await db.ensure_user(c.from_user.id,c.from_user.username,c.from_user.full_name)
    check_id=c.data.split(":",1)[1]
    try:
        row=await db.claim_check(check_id,c.from_user.id)
        if not row:
            await c.answer("Этот чек уже получен или недействителен.",show_alert=True); return
        await c.answer(f"Получено {row['amount']} GRAM!",show_alert=True)
        try:
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.reply(f"✅ Чек получен пользователем {c.from_user.full_name}.")
        except Exception: pass
    except ValueError as e: await c.answer(str(e),show_alert=True)

async def run_polling():
    await dp.start_polling(bot)
