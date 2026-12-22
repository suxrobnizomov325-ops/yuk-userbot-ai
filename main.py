import asyncio
import hashlib
import html
import logging
import os
import random
import re
import sqlite3
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import Channel, Chat


# ===================== SOZLAMALAR =====================
def _load_env_file(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
TARGET_CHANNEL_ID = int(
    os.getenv("TARGET_CHANNEL_ID") or os.getenv("CHANNEL_ID") or 0
)
CHANNEL_JOIN_URL = os.getenv("CHANNEL_JOIN_URL", "https://t.me/Trssa_1").strip()
CHANNEL_TITLE = os.getenv("CHANNEL_TITLE", "TRASSA | 1-QO'L YUKLAR").strip()

POST_INTERVAL_SEC = int(os.getenv("POST_INTERVAL_SEC", "30") or 30)
PRIMARY_WEIGHT = float(os.getenv("PRIMARY_WEIGHT", "0.35") or 0.35)
MAX_MSG_LEN = int(os.getenv("MAX_MSG_LEN", "140") or 140)
DB_PATH = Path(os.getenv("DB_PATH", "yuk_bot.db"))

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi!")
if not (API_ID and API_HASH and SESSION_STRING):
    raise SystemExit("API_ID, API_HASH yoki SESSION_STRING topilmadi!")
if not TARGET_CHANNEL_ID:
    raise SystemExit("TARGET_CHANNEL_ID topilmadi!")

# 1. Asosiy guruh (35% ulush)
PRIMARY_SOURCE = "yuk_markazi_gruupa"

# 2. Qolgan barcha yuk kanallari (dublikatlarsiz, navbatma-navbat)
OTHER_SOURCES = [
    "yuk_markaz_uzbekistan",
    "TrallerVodiy",
    "Tralleruzb",
    "furachilar_gurupa",
    "yukgruppa_dunyo",
    "uhxjccxyxjcufhhh",
    "YUKTASHUZB",
    "Yukmarkazi_labochilar",
    "qarshi1yukmarkazi",
    "yukmarkazi_furachilar_isuzu",
    "YUKMARKZIMEGA",
    "MURO8484",
    "Yuk_markazi_gruppa_Vodiy",
    "tanaryukl",
    "tanar_xizmati",
    "Buxoro_yuk_markaz",
    "fura_furachilar_yukmarkazi_rasmi",
]

ALL_SOURCES = [PRIMARY_SOURCE] + OTHER_SOURCES
ALL_SOURCES_LC = {s.lower(): s for s in ALL_SOURCES}

GREETING_RE = re.compile(
    r"^\s*(assalomu\s*alaykum|asalomu\s*alaykum|assalom|salom)\b", re.I
)
PHONE_RE = re.compile(
    r"(?:\+?998[\s\-]?\d{2}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}|\b\d{9}\b)"
)
ROUTE_RE = re.compile(
    r"\b(Toshkent|Samarqand|Buxoro|Andijon|Farg'ona|Fargona|Namangan|Qarshi|Navoiy|Jizzax|Guliston|Termiz|Urganch|Xorazm|Nukus|Angren|Qo'qon|Quva|Chust|Denov|Sherobod|Moskva|Saratov|Sterlitamak|Ivanovo)\b",
    re.I,
)
BAD_PHRASES = (
    "reklama",
    "taqiqlangan",
    "admin",
    "http://",
    "https://",
    "t.me/",
    "bo'sh moshina",
    "yuk bo'lmasa",
    "obuna bo'ling",
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s main: %(message)s",
)
logger = logging.getLogger("main")


# ===================== BAZA =====================
def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            expires_at INTEGER DEFAULT 0,
            in_channel INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sent_hashes (
            msg_hash TEXT PRIMARY KEY,
            created_at INTEGER
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS posts (
            chat_id INTEGER,
            msg_id INTEGER,
            source_url TEXT,
            phone TEXT,
            status TEXT DEFAULT 'new',
            PRIMARY KEY (chat_id, msg_id)
        )
        """
    )
    conn.commit()
    return conn


db = init_db()


def grant_trial(user_id: int, hours: int = 48) -> None:
    now_ts = int(datetime.now(timezone.utc).timestamp())
    exp = now_ts + hours * 3600
    db.execute(
        """
        INSERT INTO users (user_id, expires_at, in_channel)
        VALUES (?, ?, 0)
        ON CONFLICT(user_id) DO UPDATE SET
            expires_at = CASE WHEN users.expires_at > ? THEN users.expires_at ELSE ? END
        """,
        (user_id, exp, exp, exp),
    )
    db.commit()


def _normalize_hash(text: str) -> str:
    cleaned = re.sub(
        r"^(?:assalomu\s*alaykum[!.,\s]*|🚚\s*)+", "", text.lower(), flags=re.I
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return hashlib.md5(cleaned.encode("utf-8")).hexdigest()


# ===================== SARALASH VA NAVBAT =====================
queues: dict[str, deque[tuple[str, str]]] = {src: deque(maxlen=100) for src in ALL_SOURCES}
rr_others: deque[str] = deque(OTHER_SOURCES)
BOT_USERNAME = ""


def build_source_url(source_username: str, msg_id: Optional[int] = None) -> str:
    clean_user = source_username.lstrip("@")
    if msg_id:
        return f"https://t.me/{clean_user}/{msg_id}"
    return f"https://t.me/{clean_user}"


def normalize_phone(text: str) -> str:
    m = PHONE_RE.search(text or "")
    if not m:
        return ""
    digits = re.sub(r"\D", "", m.group(0))
    if len(digits) == 9:
        return f"+998{digits}"
    if len(digits) == 12 and digits.startswith("998"):
        return f"+{digits}"
    return m.group(0).strip()


def extract_location(text: str) -> str:
    m = ROUTE_RE.search(text or "")
    return m.group(1).capitalize() if m else "O'zbekiston"


def format_cargo_card(msg_text: str, source_url: str) -> str:
    phone = normalize_phone(msg_text) or "Ko'rsatilmagan"
    location = extract_location(msg_text)
    body_text = re.sub(r"^\s*🚚\s*", "", msg_text).strip()
    if not GREETING_RE.match(body_text):
        body_text = f"Assalomu alaykum! {body_text}"

    lines = [
        f"<b>{html.escape(CHANNEL_TITLE)}</b>",
        "🚚 <b>YUK BOR</b>",
        f"📍 {html.escape(location)}",
        f"📞 {html.escape(phone)}",
        "",
        "📝 <b>E'lon matni:</b>",
        html.escape(body_text),
        "",
        f'🔗 <a href="{html.escape(source_url)}">Manbani ochish »</a>',
    ]
    return "\n".join(lines)


def clean_short_cargo(raw_text: str) -> Optional[str]:
    if not raw_text:
        return None

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if not lines or len(lines) > 2:
        return None

    joined = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if len(joined) < 8 or len(joined) > MAX_MSG_LEN:
        return None

    low = joined.lower()
    if any(bad in low for bad in BAD_PHRASES):
        return None

    if GREETING_RE.match(joined):
        return f"🚚 {joined}"

    if len(joined) <= 95 and (
        PHONE_RE.search(joined) or "yuk" in low or "->" in low or "→" in low
    ):
        return f"Assalomu alaykum! 🚚 {joined}"

    return None


def push_cargo(source_username: str, raw_text: str, source_url: str) -> bool:
    key = ALL_SOURCES_LC.get((source_username or "").lstrip("@").lower())
    if not key:
        return False

    formatted = clean_short_cargo(raw_text)
    if not formatted:
        return False

    msg_hash = _normalize_hash(formatted)
    if db.execute("SELECT 1 FROM sent_hashes WHERE msg_hash=?", (msg_hash,)).fetchone():
        return False

    if any(_normalize_hash(text) == msg_hash for text, _ in queues[key]):
        return False

    queues[key].append((formatted, source_url))
    return True


def pop_next_cargo() -> Optional[tuple[str, str, str]]:
    if random.random() < PRIMARY_WEIGHT and queues[PRIMARY_SOURCE]:
        msg_text, source_url = queues[PRIMARY_SOURCE].popleft()
        return PRIMARY_SOURCE, msg_text, source_url

    for _ in range(len(rr_others)):
        src = rr_others[0]
        rr_others.rotate(-1)
        if queues[src]:
            msg_text, source_url = queues[src].popleft()
            return src, msg_text, source_url

    if queues[PRIMARY_SOURCE]:
        msg_text, source_url = queues[PRIMARY_SOURCE].popleft()
        return PRIMARY_SOURCE, msg_text, source_url

    return None


# ===================== AIOGRAM BOT =====================
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


def main_menu_kb():
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
    kb.row(types.InlineKeyboardButton(text="💳 1 kunlik — 10 000 so'm", callback_data="plan_1d"))
    kb.row(types.InlineKeyboardButton(text="💳 1 haftalik — 25 000 so'm", callback_data="plan_7d"))
    kb.row(types.InlineKeyboardButton(text="💳 1 oylik — 70 000 so'm", callback_data="plan_30d"))
    kb.row(
        types.InlineKeyboardButton(text="📩 SMS xabar", callback_data="sms_text"),
        types.InlineKeyboardButton(text="⏳ Limitim", callback_data="my_limit"),
    )
    return kb.as_markup()


def post_action_kb():
    kb = InlineKeyboardBuilder()
    kb.row(
        types.InlineKeyboardButton(text="✅ Qabul qilish", callback_data="post_accept"),
        types.InlineKeyboardButton(text="🚫 Bu dispech", callback_data="post_disp"),
    )
    return kb.as_markup()


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    if message.from_user:
        grant_trial(message.from_user.id, hours=48)
    await message.answer(
        "🎁 <b>Sizga 48 soatlik bepul limit berildi!</b>\n\n"
        "Kanalga kirish uchun pastdagi tugmani bosing.",
        reply_markup=main_menu_kb(),
    )


@dp.callback_query(F.data == "join_channel")
async def cb_join_channel(cb: types.CallbackQuery):
    uid = cb.from_user.id
    try:
        invite = await bot.create_chat_invite_link(
            chat_id=TARGET_CHANNEL_ID,
            name=f"u{uid}",
            creates_join_request=True,
        )
        url = invite.invite_link
    except TelegramAPIError as e:
        logger.error("Havola yaratib bo'lmadi: %s", e)
        if CHANNEL_JOIN_URL:
            url = CHANNEL_JOIN_URL
        else:
            await cb.answer("Havola yaratib bo'lmadi.", show_alert=True)
            await cb.message.answer("⚠️ Hozir havola yaratib bo'lmadi. Birozdan keyin urinib ko'ring.")
            return

    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="➡️ Kanalga o'tish", url=url))
    await cb.answer()
    await cb.message.answer("Kanalga kirish havolasi:", reply_markup=kb.as_markup())


@dp.callback_query(F.data.in_({"post_accept", "post_disp"}))
async def cb_post_action(cb: types.CallbackQuery):
    if not cb.message:
        return
    chat_id = cb.message.chat.id
    msg_id = cb.message.message_id
    new_status = "accepted" if cb.data == "post_accept" else "dispatcher"

    db.execute(
        "UPDATE posts SET status=? WHERE chat_id=? AND msg_id=?",
        (new_status, chat_id, msg_id),
    )
    db.commit()

    label = "Qabul qilindi ✅" if new_status == "accepted" else "Dispech deb belgilandi 🚫"
    await cb.answer(label, show_alert=False)
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except TelegramAPIError:
        pass


@dp.callback_query(F.data == "sms_text")
async def cb_sms_text(cb: types.CallbackQuery):
    uname = BOT_USERNAME or "bot"
    link = f"https://t.me/{uname}"
    share_text = (
        f"{link} dispecherlarning asl yordamchisi!\n"
        "Biz sizga birinchi qo'l yuklarni topib beramiz.\n\n"
        "Premium guruhdan 48 soat bepul foydalaning!"
    )
    kb = InlineKeyboardBuilder()
    kb.row(
        types.InlineKeyboardButton(
            text="📤 Telegramda ulashish",
            url=f"https://t.me/share/url?url={quote(link)}&text={quote(share_text)}",
        )
    )
    await cb.answer()
    await cb.message.answer(
        f"📩 <b>SMS / xabar matni</b> (nusxa olib yuboring):\n\n<code>{share_text}</code>",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data == "my_limit")
async def cb_my_limit(cb: types.CallbackQuery):
    cur = db.execute("SELECT expires_at FROM users WHERE user_id=?", (cb.from_user.id,))
    row = cur.fetchone()
    now_ts = int(datetime.now(timezone.utc).timestamp())
    await cb.answer()
    if not row or row[0] <= now_ts:
        await cb.message.answer("⏳ Faol limitingiz tugagan.")
        return
    rem = timedelta(seconds=row[0] - now_ts)
    hours = int(rem.total_seconds() // 3600)
    await cb.message.answer(f"⏳ Faol limitingiz: ~<b>{hours} soat</b> qoldi.")


@dp.callback_query(F.data.startswith("plan_"))
async def cb_plan(cb: types.CallbackQuery):
    labels = {
        "plan_1d": "1 kunlik — 10 000 so'm",
        "plan_7d": "1 haftalik — 25 000 so'm",
        "plan_30d": "1 oylik — 70 000 so'm",
    }
    await cb.answer()
    await cb.message.answer(
        f"💳 Tarif: <b>{labels.get(cb.data, cb.data)}</b>\n"
        "To'lov chekini adminga yuboring."
    )


@dp.chat_join_request()
async def on_join_request(req: types.ChatJoinRequest):
    if req.chat.id != TARGET_CHANNEL_ID:
        return
    try:
        await bot.approve_chat_join_request(TARGET_CHANNEL_ID, req.from_user.id)
        db.execute(
            "UPDATE users SET in_channel=1 WHERE user_id=?",
            (req.from_user.id,),
        )
        db.commit()
    except TelegramBadRequest as e:
        logger.warning("Join request tasdiqlanmadi: %s", e)


# ===================== TELETHON + YUBORISH SIKLI =====================
client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)


@client.on(events.NewMessage())
async def on_source_message(event: events.NewMessage.Event):
    if event.is_private:
        return
    chat = await event.get_chat()
    if not isinstance(chat, (Channel, Chat)):
        return
    uname = getattr(chat, "username", "") or ""
    if not uname:
        return
    source_url = build_source_url(uname, getattr(event.message, "id", None))
    if push_cargo(uname, event.raw_text or "", source_url):
        logger.info("Navbatga qo'shildi: @%s", uname)


async def publisher_loop() -> None:
    while True:
        await asyncio.sleep(POST_INTERVAL_SEC)
        item = pop_next_cargo()
        if not item:
            continue
        src, msg_text, source_url = item
        msg_hash = _normalize_hash(msg_text)
        if db.execute("SELECT 1 FROM sent_hashes WHERE msg_hash=?", (msg_hash,)).fetchone():
            continue

        phone = normalize_phone(msg_text)
        post_body = format_cargo_card(msg_text, source_url)

        try:
            sent = await bot.send_message(
                TARGET_CHANNEL_ID,
                post_body,
                reply_markup=post_action_kb(),
                disable_web_page_preview=True,
            )
            now_ts = int(datetime.now(timezone.utc).timestamp())
            db.execute(
                "INSERT OR IGNORE INTO sent_hashes (msg_hash, created_at) VALUES (?, ?)",
                (msg_hash, now_ts),
            )
            db.execute(
                """
                INSERT OR REPLACE INTO posts (chat_id, msg_id, source_url, phone, status)
                VALUES (?, ?, ?, ?, 'new')
                """,
                (TARGET_CHANNEL_ID, sent.message_id, source_url, phone),
            )
            db.commit()
            logger.info("Kanalga yuborildi (manba=@%s)", src)
        except TelegramAPIError as e:
            logger.error("Kanalga yuborishda xato (@%s): %s", src, e)


async def main() -> None:
    global BOT_USERNAME
    me = await bot.get_me()
    BOT_USERNAME = me.username or ""

    await client.start()
    logger.info("Telethon ishga tushdi. Asosiy manba (35%%): @%s", PRIMARY_SOURCE)

    pub_task = asyncio.create_task(publisher_loop())
    try:
        await dp.start_polling(bot)
    finally:
        pub_task.cancel()
        await client.disconnect()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
