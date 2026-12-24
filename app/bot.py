
import asyncio
import os
import re
import uuid
from decimal import Decimal, ROUND_HALF_UP

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    LinkPreviewOptions,
    WebAppInfo,
)

from . import db


WEBAPP_URL = (
    os.getenv("WEBAPP_URL")
    or os.getenv("PUBLIC_BASE_URL")
    or "https://ravishing-renewal-production.up.railway.app"
).rstrip("/")

BOT_USERNAME = "GramWalletAppBot"
MINI_APP_SHORT_NAME = "GramWallet"

MINI_APP_LINK = (
    f"https://t.me/{BOT_USERNAME}/{MINI_APP_SHORT_NAME}"
)

OWNER_ID = int(os.getenv("OWNER_ID", "0"))


bot = Bot(
    token=os.environ["BOT_TOKEN"],
    default=DefaultBotProperties(parse_mode="HTML"),
)

dp = Dispatcher()


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and user_id == OWNER_ID


def amount_int(raw):
    if not re.fullmatch(r"\d+", raw):
        raise ValueError(
            "Сумма должна быть целым положительным числом."
        )

    n = int(raw)

    if n <= 0 or n > 10_000_000:
        raise ValueError(
            "Сумма должна быть от 1 до 10 000 000 GRAM."
        )

    return n


async def register(message: Message):
    u = message.from_user

    if u:
        await db.ensure_user(
            u.id,
            u.username,
            u.full_name,
        )


async def send_context_message(
    message: Message,
    text: str,
    **kwargs,
):
    if message.business_connection_id:
        return await bot.send_message(
            chat_id=message.chat.id,
            text=text,
            business_connection_id=message.business_connection_id,
            **kwargs,
        )

    return await message.answer(text, **kwargs)


async def delete_context_message(message: Message):
    try:
        if message.business_connection_id:
            await bot.delete_message(
                chat_id=message.chat.id,
                message_id=message.message_id,
                business_connection_id=message.business_connection_id,
            )
        else:
            await message.delete()
    except Exception:
        pass


# START
@dp.message(CommandStart())
async def start(m: Message):
    await register(m)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="👛 Открыть кошелёк",
                    url=MINI_APP_LINK,
                )
            ]
        ]
    )

    await m.answer(
        "👛 <b>GRAM Wallet</b>",
        reply_markup=kb,
    )


# HELP
@dp.message(Command("help"))
async def help_cmd(m: Message):
    await register(m)

    text = (
        "📌 <b>Команды GRAM Wallet</b>\n\n"
        "<b>Пользовательские команды:</b>\n"
        "/check &lt;сумма&gt; [ru|en] — создать чек\n"
        "/setlang &lt;ru|en&gt; — язык чеков\n"
        "/setbalance &lt;сумма&gt; — установить виртуальный баланс\n"
        "/addtx &lt;+/-сумма&gt; [название] — изменить баланс\n"
        "/deltx &lt;номер|last|all&gt; — удалить запись из истории\n"
        "/txs — история операций\n"
        "/setname &lt;имя&gt; — имя на чеках\n\n"
        "<b>Команды владельца:</b>\n"
        "/giveaccess &lt;ID&gt; — выдать постоянный доступ\n"
        "/giveaccess &lt;ID&gt; &lt;дни&gt; — выдать доступ на срок\n"
        "/removeaccess &lt;ID&gt; — отозвать доступ\n\n"
        "Чеки резервируют сумму с баланса автора. "
        "Получить чек может любой пользователь, включая автора. "
        "Первый нажавший получает сумму."
    )

    await m.answer(text)


# GIVE ACCESS
@dp.message(Command("giveaccess"))
async def giveaccess(m: Message):
    if not is_owner(m.from_user.id):
        return await m.answer(
            "⛔ Эта команда доступна только владельцу."
        )

    p = (m.text or "").split()

    try:
        if len(p) not in (2, 3):
            raise ValueError(
                "Использование:\n"
                "/giveaccess ID — навсегда\n"
                "/giveaccess ID 7 — на 7 дней"
            )

        if not p[1].isdigit():
            raise ValueError(
                "Telegram ID должен быть числом."
            )

        target_id = int(p[1])

        if target_id <= 0:
            raise ValueError(
                "Некорректный Telegram ID."
            )

        days = None

        if len(p) == 3:
            if not p[2].isdigit():
                raise ValueError(
                    "Количество дней должно быть числом."
                )

            days = int(p[2])

            if not 1 <= days <= 36500:
                raise ValueError(
                    "Срок должен быть от 1 до 36500 дней."
                )

        await db.grant_check_access(target_id, days)

        if days is None:
            await m.answer(
                f"✅ Пользователю <code>{target_id}</code> "
                "выдан постоянный доступ к созданию чеков."
            )
        else:
            await m.answer(
                f"✅ Пользователю <code>{target_id}</code> "
                f"выдан доступ к созданию чеков на {days} дн."
            )

    except ValueError as e:
        await m.answer(str(e))


# REMOVE ACCESS
@dp.message(Command("removeaccess"))
async def removeaccess(m: Message):
    if not is_owner(m.from_user.id):
        return await m.answer(
            "⛔ Эта команда доступна только владельцу."
        )

    p = (m.text or "").split()

    if (
        len(p) != 2
        or not p[1].isdigit()
        or int(p[1]) <= 0
    ):
        return await m.answer(
            "Использование: /removeaccess 123456789"
        )

    target_id = int(p[1])

    removed = await db.remove_check_access(target_id)

    if removed:
        await m.answer(
            f"✅ Доступ пользователя <code>{target_id}</code> отозван."
        )
    else:
        await m.answer(
            "У этого пользователя нет записи доступа."
        )


# LANGUAGE
@dp.message(Command("setlang"))
async def setlang(m: Message):
    await register(m)

    p = (m.text or "").split()

    if len(p) != 2 or p[1] not in ("ru", "en"):
        return await m.answer(
            "Использование: /setlang ru или /setlang en"
        )

    await db.set_language(m.from_user.id, p[1])
    await m.answer("Язык чеков обновлён.")


# SET BALANCE
@dp.message(Command("setbalance"))
async def setbalance(m: Message):
    await register(m)

    p = (m.text or "").split()

    try:
        if len(p) != 2:
            raise ValueError(
                "Использование: /setbalance <сумма>"
            )

        n = amount_int(p[1])
        await db.set_balance(m.from_user.id, n)

        saved = await db.get_user(m.from_user.id)

        await m.answer(
            f"Баланс в базе установлен: "
            f"<b>{saved['balance']} GRAM</b>.\n"
            "Откройте мини-приложение заново, чтобы увидеть обновление."
        )

    except ValueError as e:
        await m.answer(str(e))


# ADD TRANSACTION
@dp.message(Command("addtx"))
async def addtx(m: Message):
    await register(m)

    p = (m.text or "").split(maxsplit=1)

    try:
        if len(p) < 2:
            raise ValueError(
                "Использование: /addtx +50 Название"
            )

        parts = p[1].split(maxsplit=1)
        raw = parts[0]

        if not re.fullmatch(r"[+-]\d+", raw):
            raise ValueError(
                "Укажите сумму со знаком, например +50 или -20."
            )

        n = int(raw)

        if n == 0 or abs(n) > 10_000_000:
            raise ValueError("Недопустимая сумма.")

        bal = await db.update_balance(
            m.from_user.id,
            n,
            parts[1] if len(parts) > 1 else "Ручная операция",
        )

        await m.answer(
            f"Операция добавлена. Баланс: <b>{bal} GRAM</b>."
        )

    except ValueError as e:
        await m.answer(str(e))


# TRANSACTIONS
@dp.message(Command("txs"))
async def txs(m: Message):
    await register(m)

    rows = await db.transactions(m.from_user.id)

    if not rows:
        return await m.answer("История пока пуста.")

    lines = ["📊 <b>Ваши операции</b>"]

    for i, r in enumerate(rows[:50], 1):
        sign = "+" if r["amount"] > 0 else ""
        lines.append(
            f"{i}. #{r['id']}  {sign}{r['amount']} GRAM — {r['title']}"
        )

    await m.answer("\n".join(lines))


# DELETE TRANSACTIONS
@dp.message(Command("deltx"))
async def deltx(m: Message):
    await register(m)

    p = (m.text or "").split()

    try:
        if len(p) != 2:
            raise ValueError(
                "Использование: /deltx <номер|last|all>"
            )

        await db.delete_transactions(
            m.from_user.id,
            p[1],
        )

        await m.answer("Записи удалены из истории.")

    except ValueError as e:
        await m.answer(str(e))


# SET NAME
@dp.message(Command("setname"))
async def setname(m: Message):
    await register(m)

    p = (m.text or "").split(maxsplit=1)

    if len(p) != 2 or len(p[1]) > 40:
        return await m.answer(
            "Использование: /setname <имя до 40 символов>"
        )

    await db.set_name(m.from_user.id, p[1])
    await m.answer("Имя на чеках обновлено.")


# CREATE CHECK
@dp.business_message(Command("check"))
@dp.message(Command("check"))
async def check(m: Message):
    if not m.from_user:
        return

    await register(m)

    if not is_owner(m.from_user.id):
        if not await db.has_check_access(m.from_user.id):
            return await send_context_message(
                m,
                "⛔ У вас нет доступа к созданию чеков.\n"
                "Обратитесь к владельцу бота.",
            )

    p = (m.text or "").split()

    try:
        if len(p) not in (2, 3):
            raise ValueError(
                "Использование: /check <сумма> [ru|en]"
            )

        n = amount_int(p[1])
        user = await db.get_user(m.from_user.id)

        lang = (
            p[2].lower()
            if len(p) == 3
            else user["language"]
        )

        if lang not in ("ru", "en"):
            raise ValueError(
                "Язык должен быть ru или en."
            )

        check_id = uuid.uuid4().hex[:12]

        button = (
            f"Получить {n} GRAM"
            if lang == "ru"
            else f"Claim {n} GRAM"
        )

        check_url = (
            f"{WEBAPP_URL}/chk/{check_id}?v={check_id}"
        )

        # Telegram Mini App deep link.
        claim_url = (
            f"{MINI_APP_LINK}?startapp={check_id}"
        )

        # Business: обычная URL-кнопка.
        # Личный чат: Telegram Mini App WebApp-кнопка.
        if m.business_connection_id:
            claim_button = InlineKeyboardButton(
                text=button,
                url=claim_url,
            )
        else:
            claim_button = InlineKeyboardButton(
                text=button,
                web_app=WebAppInfo(
                    url=f"{WEBAPP_URL}/?claim={check_id}"
                ),
            )

        kb = InlineKeyboardMarkup(
            inline_keyboard=[[claim_button]]
        )

        try:
            gram_usd_rate = Decimal(
                os.getenv("GRAM_USD_RATE", "1.341")
            )
        except Exception:
            gram_usd_rate = Decimal("1.341")

        usd_value = (
            Decimal(n) * gram_usd_rate
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

        message_text = (
            f'<a href="{check_url}">\u2063</a>'
            f'💎 <b>Чек на {n} GRAM (${usd_value:,.2f}).</b>'
        )

        # Создаём чек и резервируем сумму.
        await db.create_check(
            check_id,
            m.from_user.id,
            n,
            lang,
            None,
        )

        # Отправляем чек.
        if m.business_connection_id:
            await bot.send_message(
                chat_id=m.chat.id,
                text=message_text,
                reply_markup=kb,
                link_preview_options=LinkPreviewOptions(
                    url=check_url,
                    prefer_large_media=True,
                    show_above_text=True,
                ),
                business_connection_id=m.business_connection_id,
            )
        else:
            await m.answer(
                message_text,
                reply_markup=kb,
                link_preview_options=LinkPreviewOptions(
                    url=check_url,
                    prefer_large_media=True,
                    show_above_text=True,
                ),
            )

        await delete_context_message(m)

    except ValueError as e:
        await send_context_message(m, str(e))


# CLAIM CHECK
@dp.callback_query(F.data.startswith("claim:"))
async def claim(c: CallbackQuery):
    await db.ensure_user(
        c.from_user.id,
        c.from_user.username,
        c.from_user.full_name,
    )

    check_id = c.data.split(":", 1)[1]

    try:
        row = await db.claim_check(
            check_id,
            c.from_user.id,
        )

        if not row:
            await c.answer(
                "Этот чек уже получен или недействителен.",
                show_alert=True,
            )
            return

        amount = row["amount"]

        await c.answer(
            f"Получено: {amount} GRAM!"
        )

        claimed_label = (
            f"Получено: {amount} GRAM"
            if row["language"] == "ru"
            else f"Claimed: {amount} GRAM"
        )

        claimed_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=claimed_label,
                        callback_data="claimed",
                    )
                ]
            ]
        )

        try:
            await c.message.edit_reply_markup(
                reply_markup=claimed_kb
            )
        except Exception:
            pass

    except ValueError as e:
        await c.answer(
            str(e),
            show_alert=True,
        )


# ALREADY CLAIMED
@dp.callback_query(F.data == "claimed")
async def already_claimed(c: CallbackQuery):
    await c.answer(
        "Этот чек уже получен.",
        show_alert=True,
    )


async def run_polling():
    await dp.start_polling(bot)
