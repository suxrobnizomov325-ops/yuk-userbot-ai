import asyncio
import hashlib
import html
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ChatJoinRequest,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)
from dotenv import load_dotenv
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import Channel, Chat

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env", override=False)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("main")


# ================================================================ SOZLAMALAR
def env_int(name: str, default: int = 0) -> int:
    try:
        return int((os.getenv(name) or "").strip())
    except ValueError:
        return default


def env_set(name: str) -> set:
    res = set()
    for part in (os.getenv(name) or "").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            res.add(int(part))
    return res


def env_list(name: str, default: str) -> tuple:
    return tuple(s.strip().lower() for s in (os.getenv(name) or default).split(",") if s.strip())


BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
CHANNEL_ID = env_int("TARGET_CHANNEL_ID") or env_int("CHANNEL_ID")
ADMIN_ID = env_int("ADMIN_ID")
PAY_CARD = os.getenv("PAY_CARD", "0000 0000 0000 0000")
PAY_OWNER = os.getenv("PAY_OWNER", "")
PROXY_URL = (os.getenv("PROXY_URL") or "").strip() or None
JOIN_FALLBACK_URL = (os.getenv("JOIN_FALLBACK_URL") or "").strip()
FREE_HOURS = 48
DEBUG_DROPS = (os.getenv("DEBUG_LOG_DROPPED") or "1").strip() == "1"

MAX_LEN = env_int("MAX_LEN", 420)
BLOCK_SOURCES = env_list("BLOCK_SOURCES", "targo")
BLOCK_TEXT = env_list("BLOCK_TEXT", "targo,#free")
GREETING = re.compile(
    r"^\s*(assalomu\s+alaykum|assalomu\s+aleykum|assalom\s+alaykum|assalomualaykum|salom)\b[\s,.!:\-]*",
    re.I,
)
FORWARD_PREFIX = re.compile(
    r"^\s*(?:quyidagidan\s+uzatilgan|uzatilgan\s+xabar|forwarded\s+from)[^\n:]*[:\-]?\s*",
    re.I,
)

DB_PATH = (os.getenv("DB_PATH") or "").strip() or str(BASE / "cargo_moderation.db")
try:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
except Exception:
    DB_PATH = str(BASE / "cargo_moderation.db")

PLANS = {
    "1": ("1 kunlik", 1, 10000),
    "7": ("1 haftalik", 7, 25000),
    "30": ("1 oylik", 30, 70000),
}

if not BOT_TOKEN:
    sys.exit("❌ BOT_TOKEN topilmadi. Render → Environment bo'limiga BOT_TOKEN qo'shing.")

bot = Bot(
    BOT_TOKEN,
    session=AiohttpSession(proxy=PROXY_URL, timeout=90),
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()
BOT_USERNAME = ""
pending: dict = {}
NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ")


# ================================================================ FILTR RO'YXATLARI
BLOCKED_PHRASES = [
    "lorry", "лорри", "lorry_filter_bot", "yuk top bot", "o'zbekiston ichki yuki",
    "odam qo'shing", "odam qo'shishingiz", "guruhda yozish uchun", "yozish uchun guruhga",
    "qo'shdingiz:", "odam qo'shishni o'chirish", "hisoblaydi", "imtiyoz berish",
    "men qo'shdim", "akumulyator", "аккумулятор", "uzatilgan", "quyidagidan", "quyidagicha",
    "/guruh", "robot failed", "not a manager", "delete link", "usdt", "inr", "deposit",
    "make money", "whatsapp", "join my channel", "fraudulent fund", "mixed funds",
    "stock funds", "diip.uz", "ilovada ko'rish", "logistika o'rganib", "pulini chiqarilmayotgan",
    "kurs", "darslik", "reklama", "aksiya", "chegirma", "skidka", "obuna bo'ling",
    "kanalga o'ting", "guruhga qo'shiling", "vip guruh", "pul ishlash", "stavka",
    "kazino", "1xbet", "kredit", "mikroqarz",
]
FOREIGN_WORDS = [
    "rossiya", "россия", "moskva", "москва", "масква", "maskva", "piter", "peterburg",
    "петербург", "qozog'iston", "kazaxstan", "казахстан", "olmaota", "almaty", "astana",
    "shymkent", "qirg'iziston", "bishkek", "tojikiston", "dushanbe", "turkmaniston",
    "xitoy", "китай", "urunmchi", "urumchi", "kashgar", "guanchjou", "dubay", "baa",
    "turkiya", "турция", "istanbul", "gaziantep", "litva", "latviya", "polsha",
    "germaniya", "belarus", "xalqaro", "экспорт", "импорт",
]
UZBEKISTAN_REGIONS = [
    "toshkent", "тошкент", "samarqand", "самарканд", "buxoro", "бухоро", "navoiy", "навоий",
    "qashqadaryo", "qarshi", "shahrisabz", "surxondaryo", "termiz", "denov", "xorazm",
    "urgench", "xiva", "jizzax", "sirdaryo", "guliston", "andijon", "андижон", "farg'ona",
    "qo'qon", "marg'ilon", "namangan", "nukus", "qoraqalpog'iston", "chirchiq", "olmaliq",
    "angren", "bektemir", "o'zbekiston", "ўзбекистон", "vodiy", "voha",
]
CARGO_WORDS = [
    "yuk", "fura", "tent", "ref", "gazel", "labo", "isuzu", "kamaz", "man", "daf", "volvo",
    "sprinter", "tral", "tonna", "tn", "kg", "kub", "m3", "kerak", "bor", "olib ket", "jo'nat",
]
MAIN_SOURCE_KEYS = {
    "yukmarkzimega", "yuk markazi", "yuk_markazi", "yuktashuzb", "andijon_isuzu_yuk_markazi",
    "yukmarkazi_labochilar", "yuk_markaz_uzbekistan",
}
_main_title = (os.getenv("MAIN_SOURCE_TITLE") or "").strip().lower()
if _main_title:
    MAIN_SOURCE_KEYS.add(_main_title)
PRIORITY_CHATS = env_set("PRIORITY_CHAT_IDS") | env_set("MAIN_SOURCE_CHAT_ID")
_seen_hashes: set = set()


def normalize_text(raw: str) -> str:
    no_tags = re.sub(r"<[^>]+>", " ", raw or "")
    t = unicodedata.normalize("NFKC", no_tags)
    for ch in ("‘", "’", "ʻ", "ʼ", "`"):
        t = t.replace(ch, "'")
    t = FORWARD_PREFIX.sub("", t).strip()
    return " ".join(t.split()).strip()


def is_lorry_source(title: str, username: str) -> bool:
    hay = f"{title or ''} {username or ''}".lower()
    return "lorry" in hay or "лорри" in hay


def is_mostly_symbols_or_short(text: str) -> bool:
    if len(text) < 16:
        return True
    ld = re.findall(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ0-9]", text)
    if len(ld) < 8:
        return True
    return (len(ld) / max(len(text), 1)) < 0.30


def is_blocked(text: str) -> bool:
    low = normalize_text(text).lower()
    if any(p in low for p in BLOCKED_PHRASES):
        return True
    return bool(re.search(r"\b(usdt|inr|whatsapp|deposit|1xbet|lorry)\b", low))


def is_foreign_cargo(text: str) -> bool:
    low = normalize_text(text).lower()
    return any(w in low for w in FOREIGN_WORDS)


def has_uz_cargo_signals(text: str) -> bool:
    low = normalize_text(text).lower()
    if is_foreign_cargo(low):
        return False
    has_cargo = any(w in low for w in CARGO_WORDS)
    has_region = any(r in low for r in UZBEKISTAN_REGIONS)
    has_route = bool(re.search(r"(->|=>|—|–|→|➔|-|\bdan\s+.+\s+ga\b)", low))
    has_number = bool(re.search(r"\d+", low))
    return has_cargo and (has_region or has_route or has_number)


def is_main_source(chat_id, title: str, username: str) -> bool:
    if chat_id is not None and chat_id in PRIORITY_CHATS:
        return True
    hay = f"{title or ''} {username or ''}".lower()
    return any(k in hay for k in MAIN_SOURCE_KEYS)


def is_duplicate(text: str) -> bool:
    digest = hashlib.sha256(normalize_text(text).lower().encode("utf-8")).hexdigest()
    if digest in _seen_hashes:
        return True
    _seen_hashes.add(digest)
    if len(_seen_hashes) > 30000:
        _seen_hashes.clear()
    return False


# ================================================================ DB
@contextmanager
def db():
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                user_id INTEGER PRIMARY KEY, username TEXT, name TEXT,
                expires_at INTEGER DEFAULT 0, trial_used INTEGER DEFAULT 0,
                in_channel INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS payments(
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
                plan TEXT, status TEXT DEFAULT 'new');
            CREATE TABLE IF NOT EXISTS posts(
                chat_id INTEGER, msg_id INTEGER, source_url TEXT, phone TEXT,
                status TEXT DEFAULT 'new', PRIMARY KEY(chat_id, msg_id));
            CREATE TABLE IF NOT EXISTS dispatchers(phone TEXT PRIMARY KEY);
            """
        )


def upsert_user(uid, username, name):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (uid,))
        c.execute("UPDATE users SET username=?, name=? WHERE user_id=?", (username, name, uid))


def get_user(uid):
    with db() as c:
        return c.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()


def is_active(uid: int) -> bool:
    if ADMIN_ID and uid == ADMIN_ID:
        return True
    u = get_user(uid)
    return bool(u and u["expires_at"] > time.time())


def add_seconds(uid: int, seconds: int):
    u = get_user(uid)
    base = max(int(time.time()), u["expires_at"] if u else 0)
    with db() as c:
        c.execute("UPDATE users SET expires_at=? WHERE user_id=?", (base + seconds, uid))


def grant_trial(uid: int) -> bool:
    u = get_user(uid)
    if u and u["trial_used"]:
        return False
    with db() as c:
        c.execute("UPDATE users SET trial_used=1 WHERE user_id=?", (uid,))
    add_seconds(uid, FREE_HOURS * 3600)
    return True


def left_text(uid: int) -> str:
    u = get_user(uid)
    sec = (u["expires_at"] if u else 0) - int(time.time())
    if sec <= 0:
        return "⛔ Limit tugagan"
    d, h, m = sec // 86400, (sec % 86400) // 3600, (sec % 3600) // 60
    return f"⏳ Qolgan vaqt: {d} kun {h} soat {m} daqiqa" if d else f"⏳ Qolgan vaqt: {h} soat {m} daqiqa"


def is_dispatcher(phone: str) -> bool:
    with db() as c:
        return c.execute("SELECT 1 FROM dispatchers WHERE phone=?", (phone,)).fetchone() is not None


# ================================================================ KLAVIATURALAR
def kb_main() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join")]]
    for key, (name, _d, price) in PLANS.items():
        rows.append(
            [InlineKeyboardButton(text=f"💳 {name} — {money(price)} so'm", callback_data=f"buy:{key}")]
        )
    rows.append(
        [
            InlineKeyboardButton(text="📩 SMS xabar", callback_data="sms"),
            InlineKeyboardButton(text="⏳ Limitim", callback_data="me"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_post() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Qabul qilish", callback_data="accept"),
                InlineKeyboardButton(text="🚫 Bu dispech", callback_data="dispatcher"),
            ]
        ]
    )


def sms_text() -> str:
    link = f"https://t.me/{BOT_USERNAME}"
    return (
        f"{link} dispecherlarning asl yordamchisi!\n"
        "Biz sizga birinchi qo'l yuklarni topib beramiz.\n\n"
        f"Premium guruhdan {FREE_HOURS} soat bepul foydalaning!"
    )


def kb_sms_share() -> InlineKeyboardMarkup:
    link = f"https://t.me/{BOT_USERNAME}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📤 Telegramda ulashish",
                    url=f"https://t.me/share/url?url={quote(link)}&text={quote(sms_text())}",
                )
            ]
        ]
    )


# ================================================================ BOT: OBUNA
@dp.message(CommandStart(), F.chat.type == "private")
async def cmd_start(m: Message):
    uid = m.from_user.id
    upsert_user(uid, m.from_user.username, m.from_user.full_name)
    if grant_trial(uid):
        await m.answer(
            f"🎁 <b>Sizga {FREE_HOURS} soatlik bepul limit berildi!</b>\n\n"
            "Kanalga kirish uchun pastdagi tugmani bosing.",
            reply_markup=kb_main(),
        )
    else:
        await m.answer(f"👋 Xush kelibsiz!\n{left_text(uid)}", reply_markup=kb_main())


@dp.message(Command("status"), F.chat.type == "private")
async def cmd_status(m: Message):
    uid = m.from_user.id
    upsert_user(uid, m.from_user.username, m.from_user.full_name)
    u = get_user(uid)
    exp = (
        datetime.fromtimestamp(u["expires_at"]).strftime("%Y-%m-%d %H:%M")
        if u and u["expires_at"]
        else "-"
    )
    state = "✅ Faol" if is_active(uid) else "⛔ Limit tugagan"
    await m.answer(f"{state}\nFaol muddat: <b>{exp}</b> gacha\n{left_text(uid)}", reply_markup=kb_main())


@dp.message(Command("sms"), F.chat.type == "private")
async def cmd_sms(m: Message):
    await m.answer(
        f"📩 <b>SMS / xabar matni</b> (nusxa olib yuboring):\n\n<code>{html.escape(sms_text())}</code>",
        reply_markup=kb_sms_share(),
    )


@dp.callback_query(F.data == "sms")
async def cb_sms(cb: CallbackQuery):
    await cb.answer()
    if cb.message:
        await cb.message.answer(
            f"📩 <b>SMS / xabar matni</b> (nusxa olib yuboring):\n\n<code>{html.escape(sms_text())}</code>",
            reply_markup=kb_sms_share(),
        )


@dp.callback_query(F.data == "me")
async def cb_me(cb: CallbackQuery):
    await cb.answer(left_text(cb.from_user.id), show_alert=True)


@dp.callback_query(F.data == "join")
async def cb_join(cb: CallbackQuery):
    await cb.answer()
    if not cb.message:
        return
    uid = cb.from_user.id
    if not is_active(uid):
        await cb.message.answer("⛔ Bepul limitingiz tugagan. Tarif tanlang:", reply_markup=kb_main())
        return
    join_url = ""
    if CHANNEL_ID:
        try:
            link = await bot.create_chat_invite_link(CHANNEL_ID, name=f"u{uid}", creates_join_request=True)
            join_url = link.invite_link
        except Exception as exc:
            log.error("Havola yaratib bo'lmadi: %s", exc)
            if ADMIN_ID:
                try:
                    await bot.send_message(
                        ADMIN_ID, f"⚠️ Kirish havolasi xatosi:\n<code>{html.escape(str(exc))}</code>"
                    )
                except Exception:
                    pass
    join_url = join_url or JOIN_FALLBACK_URL
    if not join_url:
        await cb.message.answer("⚠️ Hozir havola yaratib bo'lmadi. Birozdan keyin urinib ko'ring.")
        return
    await cb.message.answer(
        f"✅ {left_text(uid)}\nQuyidagi tugmani bosib so'rov yuboring — avtomatik qabul qilinasiz.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="📺 Kanalga kirish", url=join_url)]]
        ),
    )


@dp.chat_join_request()
async def on_join_request(req: ChatJoinRequest):
    if not CHANNEL_ID or req.chat.id != CHANNEL_ID:
        return
    uid = req.from_user.id
    upsert_user(uid, req.from_user.username, req.from_user.full_name)
    try:
        if is_active(uid):
            await req.approve()
            with db() as c:
                c.execute("UPDATE users SET in_channel=1 WHERE user_id=?", (uid,))
        else:
            await req.decline()
            await bot.send_message(
                req.user_chat_id,
                "⛔ Kanalga kirish uchun avval botdan obuna bo'ling.\n"
                f"👉 @{BOT_USERNAME}",
                reply_markup=kb_main(),
            )
    except Exception as exc:
        log.warning("join_request xatosi: %s", exc)


@dp.callback_query(F.data.startswith("buy:"))
async def cb_buy(cb: CallbackQuery):
    key = cb.data.split(":")[1]
    if key not in PLANS or not cb.message:
        await cb.answer()
        return
    name, _d, price = PLANS[key]
    pending[cb.from_user.id] = key
    await cb.answer()
    await cb.message.answer(
        f"💳 <b>{name}</b> — {money(price)} so'm\n\n"
        f"Karta: <code>{PAY_CARD}</code>\n{html.escape(PAY_OWNER)}\n\n"
        "To'lovni qilib, <b>chek rasmini shu yerga yuboring</b>. Admin tasdiqlagach kanalga kirasiz."
    )


@dp.message(F.photo, F.chat.type == "private")
async def on_check(m: Message):
    key = pending.pop(m.from_user.id, None)
    if not key:
        await m.answer("Avval tarifni tanlang:", reply_markup=kb_main())
        return
    with db() as c:
        pid = c.execute(
            "INSERT INTO payments(user_id, plan) VALUES(?,?)",
            (m.from_user.id, key),
        ).lastrowid
    name, _d, price = PLANS[key]
    if ADMIN_ID:
        await bot.send_photo(
            ADMIN_ID,
            m.photo[-1].file_id,
            caption=f"💰 To'lov #{pid}\n👤 {html.escape(m.from_user.full_name)} "
            f"(@{m.from_user.username or '-'}) id={m.from_user.id}\n"
            f"📦 {name} — {money(price)} so'm",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"ok:{pid}"),
                        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"no:{pid}"),
                    ]
                ]
            ),
        )
    await m.answer("✅ Chek adminga yuborildi. Tasdiqlanishini kuting.")


@dp.callback_query(F.data.regexp(r"^(ok|no):\d+$"))
async def cb_admin(cb: CallbackQuery):
    if not ADMIN_ID or cb.from_user.id != ADMIN_ID:
        await cb.answer("Faqat admin", show_alert=True)
        return
    act, pid = cb.data.split(":")
    with db() as c:
        p = c.execute("SELECT * FROM payments WHERE id=?", (int(pid),)).fetchone()
        if not p or p["status"] != "new":
            await cb.answer("Allaqachon ko'rib chiqilgan", show_alert=True)
            return
        c.execute(
            "UPDATE payments SET status=? WHERE id=?",
            ("paid" if act == "ok" else "rejected", int(pid)),
        )
    uid = p["user_id"]
    try:
        if act == "ok":
            name, days, _ = PLANS[p["plan"]]
            add_seconds(uid, days * 86400)
            await bot.send_message(
                uid, f"✅ To'lov tasdiqlandi: <b>{name}</b>\n{left_text(uid)}", reply_markup=kb_main()
            )
            tag = "\n\n✅ TASDIQLANDI"
        else:
            await bot.send_message(uid, "❌ To'lov tasdiqlanmadi. Admin bilan bog'laning.")
            tag = "\n\n❌ RAD ETILDI"
        if cb.message:
            await cb.message.edit_caption(caption=(cb.message.caption or "") + tag)
    except Exception as exc:
        log.warning("cb_admin xatosi: %s", exc)
    await cb.answer()


@dp.message(Command("give"), F.from_user.id == ADMIN_ID)
async def cmd_give(m: Message):
    try:
        _, uid, days = m.text.split()
        upsert_user(int(uid), None, None)
        add_seconds(int(uid), int(days) * 86400)
        await m.answer("Berildi ✅")
    except Exception:
        await m.answer("Format: /give USER_ID KUN")


@dp.message(Command("id"))
async def cmd_id(m: Message):
    await m.answer(f"ID: <code>{m.chat.id}</code>")


@dp.message(Command("setup"), F.from_user.id == ADMIN_ID)
async def cmd_setup(m: Message):
    if not CHANNEL_ID:
        await m.answer("TARGET_CHANNEL_ID sozlanmagan")
        return
    try:
        msg = await bot.send_message(
            CHANNEL_ID,
            "Assalomu alaykum! Bu premium guruh — <b>birinchi qo'l yuklar</b> markazi.\n"
            "🚚 Faqat O'zbekiston bo'ylab yuklar.\n"
            "✅ Yukni olish uchun «Qabul qilish», dispecher bo'lsa «Bu dispech» tugmasini bosing.",
        )
        await bot.pin_chat_message(CHANNEL_ID, msg.message_id)
    except Exception as exc:
        await m.answer(f"Xato: <code>{html.escape(str(exc))}</code>")


# ================================================================ KANAL TUGMALARI
@dp.callback_query(F.data.in_({"accept", "dispatcher"}))
async def cb_post(cb: CallbackQuery):
    if not cb.message:
        await cb.answer()
        return
    chat_id, msg_id = cb.message.chat.id, cb.message.message_id
    with db() as c:
        row = c.execute(
            "SELECT phone FROM posts WHERE chat_id=? AND msg_id=?", (chat_id, msg_id)
        ).fetchone()
        phone = row["phone"] if row else ""
        if cb.data == "accept":
            c.execute("UPDATE posts SET status='accepted' WHERE chat_id=? AND msg_id=?", (chat_id, msg_id))
            label, alert = "✅ Qabul qilindi", "Qabul qilindi!"
        else:
            c.execute("UPDATE posts SET status='dispatcher' WHERE chat_id=? AND msg_id=?", (chat_id, msg_id))
            if phone:
                c.execute("INSERT OR IGNORE INTO dispatchers(phone) VALUES(?)", (phone,))
            label, alert = "🚫 Dispech deb belgilandi", "Dispecher bazasiga qo'shildi!"
    try:
        await cb.message.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text=label, callback_data="done")]]
            )
        )
    except Exception:
        pass
    await cb.answer(alert, show_alert=(cb.data == "dispatcher"))


@dp.callback_query(F.data == "done")
async def cb_done(cb: CallbackQuery):
    await cb.answer()


# ================================================================ MUDDAT TUGAGANLARNI CHIQARISH
async def expiry_loop():
    while True:
        try:
            if CHANNEL_ID:
                with db() as c:
                    rows = c.execute(
                        "SELECT user_id FROM users WHERE in_channel=1 AND expires_at<?",
                        (int(time.time()),),
                    ).fetchall()
                for r in rows:
                    uid = r["user_id"]
                    if ADMIN_ID and uid == ADMIN_ID:
                        continue
                    try:
                        await bot.ban_chat_member(CHANNEL_ID, uid)
                        await bot.unban_chat_member(CHANNEL_ID, uid, only_if_banned=True)
                    except Exception as exc:
                        log.warning("Chiqarib bo'lmadi %s: %s", uid, exc)
                    with db() as c:
                        c.execute("UPDATE users SET in_channel=0 WHERE user_id=?", (uid,))
                    try:
                        await bot.send_message(
                            uid,
                            "⛔ Limitingiz tugadi, guruhdan chiqarildingiz.\n"
                            "Davom etish uchun tarif tanlang:",
                            reply_markup=kb_main(),
                        )
                    except Exception:
                        pass
        except Exception as exc:
            log.warning("expiry_loop: %s", exc)
        await asyncio.sleep(60)


# ================================================================ YUKNI QISQA KARTOCHKAGA AYLANTIRISH
REGIONS = [
    ("Toshkent", ("toshkent", "tashkent", "тошкент", "ташкент")),
    ("Samarqand", ("samarqand", "самарканд")),
    ("Buxoro", ("buxor", "бухор")),
    ("Navoiy", ("navoi", "навои")),
    ("Qashqadaryo", ("qashqadaryo", "qarshi", "shahrisabz")),
    ("Surxondaryo", ("surxondaryo", "termiz", "denov")),
    ("Xorazm", ("xorazm", "urgench", "xiva")),
    ("Jizzax", ("jizzax",)),
    ("Sirdaryo", ("sirdaryo", "guliston")),
    ("Andijon", ("andijon", "андижон")),
    ("Farg'ona", ("farg'on", "fargon", "farxon", "qo'qon", "marg'ilon")),
    ("Namangan", ("namangan",)),
    ("Qoraqalpog'iston", ("nukus", "qoraqalpo")),
]
TRANSPORTS = [
    ("Fura", "fura"), ("Tent", "tent"), ("Ref", "ref"), ("Gazel", "gazel"),
    ("Labo", "labo"), ("Isuzu", "isuzu"), ("Kamaz", "kamaz"), ("Damas", "damas"),
    ("Sprinter", "sprinter"), ("Tral", "tral"), ("MAN", "man"), ("DAF", "daf"),
    ("Volvo", "volvo"),
]
PHONE_RE = r"(?:\+?998[\s\-]?)?(\d{2})[\s\-]?(\d{3})[\s\-]?(\d{2})[\s\-]?(\d{2})\b"


def extract_route(low: str) -> str:
    found = []
    for name, stems in REGIONS:
        pos = [low.find(s) for s in stems if s in low]
        if pos:
            found.append((min(pos), name))
    names = [n for _, n in sorted(found)]
    if len(names) >= 2:
        return f"{names[0]} → {names[1]}"
    return names[0] if names else ""


def extract_transport(low: str) -> str:
    for name, key in TRANSPORTS:
        pat = rf"\b{key}\b" if len(key) <= 4 else rf"\b{key}\w*"
        if re.search(pat, low):
            return name
    return ""


def extract_weight(low: str) -> str:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(tonna|tn|t|kg|kub|m3|кг|тонн\w*)\b", low)
    return f"{m.group(1)} {m.group(2)}" if m else ""


def extract_phone(text: str) -> str:
    m = re.search(PHONE_RE, text)
    if m:
        return "+998" + "".join(m.groups())
    u = re.search(r"@[A-Za-z0-9_]{4,}", text)
    return u.group(0) if u else ""


def all_phones(text: str) -> set:
    return {"".join(m.groups()) for m in re.finditer(PHONE_RE, text)}


def is_multi_cargo(text: str) -> bool:
    low = text.lower()
    return (low.count("yuk bor") + low.count("yuk_bor") >= 3) or len(all_phones(text)) >= 3


def build_card(clean: str, phone: str, url: str) -> str:
    low = clean.lower()
    lines = ["🚚 <b>YUK BOR</b>"]
    for icon, val in (
        ("📍", extract_route(low)),
        ("🚛", extract_transport(low)),
        ("⚖️", extract_weight(low)),
        ("📞", phone),
    ):
        if val:
            lines.append(f"{icon} {html.escape(val)}")
    short = clean if len(clean) <= 350 else clean[:350] + "…"
    lines += ["", "📝 <b>E'lon matni:</b>", html.escape(short)]
    if url:
        lines += ["", f'🔗 <a href="{url}">Manbani ochish »</a>']
    return "\n".join(lines)


def msg_url(chat, chat_id, msg_id) -> str:
    u = getattr(chat, "username", None)
    if u:
        return f"https://t.me/{u}/{msg_id}"
    s = str(chat_id)
    return f"https://t.me/c/{s[4:]}/{msg_id}" if s.startswith("-100") else ""


def drop(reason: str, chat_id, title: str):
    if DEBUG_DROPS:
        log.info("DROP reason=%s chat=%s title=%s", reason, chat_id, title)


async def send_to_group(card: str):
    for _attempt in range(3):
        try:
            return await bot.send_message(
                CHANNEL_ID, card, reply_markup=kb_post(), link_preview_options=NO_PREVIEW
            )
        except TelegramRetryAfter as exc:
            log.warning("Telegram limiti: %s soniya kutiladi", exc.retry_after)
            await asyncio.sleep(exc.retry_after + 1)
    return None


# ================================================================ USERBOT
send_lock = asyncio.Lock()


async def on_new(event):
    try:
        if event.is_private or (CHANNEL_ID and event.chat_id == CHANNEL_ID):
            return
        raw = (event.raw_text or "").strip()
        if not raw:
            return
        chat = await event.get_chat()
        if chat is None:
            return
        is_ch = isinstance(chat, Channel) and not getattr(chat, "megagroup", False)
        is_grp = isinstance(chat, Chat) or (
            isinstance(chat, Channel) and getattr(chat, "megagroup", False)
        )
        if not (is_ch or is_grp):
            return
        cid = event.chat_id
        title = getattr(chat, "title", "") or str(cid)
        uname = getattr(chat, "username", "") or ""

        if is_lorry_source(title, uname):
            return drop("lorry_source", cid, title)
        clean = normalize_text(raw)
        if any(b in f"{title} {uname}".lower() for b in BLOCK_SOURCES):
            return drop("block_source", cid, title)
        if any(b in clean.lower() for b in BLOCK_TEXT):
            return drop("block_text", cid, title)
        clean = GREETING.sub("", clean).strip()
        if len(clean) > MAX_LEN:
            return drop("max_len", cid, title)
        if is_multi_cargo(clean):
            return drop("multi_cargo", cid, title)
        if is_mostly_symbols_or_short(clean):
            return drop("short_or_symbols", cid, title)
        if is_blocked(clean):
            return drop("blocked_phrase", cid, title)
        if is_foreign_cargo(clean):
            return drop("foreign_cargo", cid, title)

        main_src = is_main_source(cid, title, uname)
        if getattr(event.message, "fwd_from", None) and not main_src:
            return drop("fwd_not_main", cid, title)
        if not main_src and not has_uz_cargo_signals(clean):
            return drop("no_uz_signals", cid, title)

        phone = extract_phone(clean)
        if not phone:
            return drop("no_phone", cid, title)
        if is_dispatcher(phone):
            return drop("dispatcher", cid, title)
        if is_duplicate(clean):
            return drop("duplicate", cid, title)
        if not CHANNEL_ID:
            return drop("no_target_channel_id", cid, title)

        url = msg_url(chat, cid, event.message.id)
        card = build_card(clean, phone, url)
        async with send_lock:
            try:
                sent = await send_to_group(card)
                if sent:
                    with db() as c:
                        c.execute(
                            "INSERT OR REPLACE INTO posts(chat_id,msg_id,source_url,phone) VALUES(?,?,?,?)",
                            (CHANNEL_ID, sent.message_id, url, phone),
                        )
                    log.info("Yuk yuborildi (manba=%s)", title)
            except Exception as exc:
                log.error("Guruhga yuborib bo'lmadi (%s): %s", CHANNEL_ID, exc)
            await asyncio.sleep(1.5)
    except Exception as exc:
        log.warning("on_new xatosi: %s", exc)


async def run_userbot():
    api_id = (os.getenv("API_ID") or "").strip()
    api_hash = (os.getenv("API_HASH") or "").strip()
    if not api_id.isdigit() or not api_hash:
        log.error("API_ID / API_HASH yo'q yoki noto'g'ri — userbot o'chirilgan, bot ishlayveradi.")
        await asyncio.sleep(3600)
        return
    session_str = (os.getenv("SESSION_STRING") or "").strip()
    session = (
        StringSession(session_str)
        if session_str
        else str(BASE / (os.getenv("SESSION_NAME") or "yuk_userbot_session"))
    )

    client = TelegramClient(session, int(api_id), api_hash, connection_retries=-1)
    client.add_event_handler(on_new, events.NewMessage(incoming=True))
    try:
        await client.connect()
        if not await client.is_user_authorized():
            log.error(
                "Userbot sessiyasi yo'q. Render → Environment'ga SESSION_STRING qo'shing. Bot esa ishlayveradi."
            )
            await asyncio.sleep(600)
            return
        await client.get_dialogs()
        log.info("Userbot ishga tushdi")
        await client.run_until_disconnected()
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


# ================================================================ BOT ISHGA TUSHIRISH
async def run_bot():
    global BOT_USERNAME
    for attempt in range(1, 31):
        try:
            BOT_USERNAME = (await bot.get_me()).username or ""
            break
        except Exception as exc:
            log.warning("Telegramga ulanib bo'lmadi (%s/30): %s", attempt, exc)
            await asyncio.sleep(5)
    else:
        raise RuntimeError("Telegram API ga ulanib bo'lmadi")

    if ADMIN_ID:
        try:
            if CHANNEL_ID:
                ch = await bot.get_chat(CHANNEL_ID)
                text = f"✅ Bot ishga tushdi: @{BOT_USERNAME}\n📺 Guruh: {html.escape(ch.title or '')}"
            else:
                text = "⚠️ TARGET_CHANNEL_ID sozlanmagan!"
        except Exception as exc:
            text = f"⚠️ Guruhga ulanib bo'lmadi:\n<code>{html.escape(str(exc))}</code>"
        try:
            await bot.send_message(ADMIN_ID, text)
        except Exception:
            pass

    log.info("Bot polling boshlandi: @%s | CHANNEL_ID=%s", BOT_USERNAME, CHANNEL_ID)
    await dp.start_polling(bot, handle_signals=False)


async def supervise(name: str, factory, delay: int = 10):
    while True:
        try:
            await factory()
            log.warning("%s to'xtadi, qayta ishga tushiriladi", name)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("%s xatosi: %s — %s soniyadan keyin qayta uriniladi", name, exc, delay)
        await asyncio.sleep(delay)


async def main():
    init_db()
    try:
        await asyncio.gather(
            supervise("bot", run_bot),
            supervise("userbot", run_userbot),
            supervise("expiry", expiry_loop, delay=60),
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
