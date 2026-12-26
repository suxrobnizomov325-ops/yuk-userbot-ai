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

# To'lov kartasi va tariflar (o'zingizning kartangizni .env ga yozing)
CARD_NUMBER = os.getenv("CARD_NUMBER", "8600 0000 0000 0000").strip()
CARD_OWNER = os.getenv("CARD_OWNER", "Ism Familiya").strip()

TARIFFS = {
    "plan_7d": {"label": "1 haftalik", "price": 15000, "days": 7},
    "plan_30d": {"label": "1 oylik", "price": 55000, "days": 30},
}

POST_INTERVAL_SEC = int(os.getenv("POST_INTERVAL_SEC", "30") or 30)
PRIMARY_WEIGHT = float(os.getenv("PRIMARY_WEIGHT", "0.45") or 0.45)
MAX_MSG_LEN = int(os.getenv("MAX_MSG_LEN", "140") or 140)
DB_PATH = Path(os.getenv("DB_PATH", "yuk_bot.db"))

# Faqat O'zbekiston hududidagi yuklar. Chet el manzillari tashlanadi.
ONLY_UZBEKISTAN = os.getenv("ONLY_UZBEKISTAN", "1").strip() not in ("0", "false", "no")

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi!")
if not (API_ID and API_HASH and SESSION_STRING):
    raise SystemExit("API_ID, API_HASH yoki SESSION_STRING topilmadi!")
if not TARGET_CHANNEL_ID:
    raise SystemExit("TARGET_CHANNEL_ID topilmadi!")

# 1. Asosiy guruh (35% ulush)
PRIMARY_SOURCE = "YUKMARKZIMEGA"

# 2. Qolgan barcha yuk kanallari (dublikatlarsiz, navbatma-navbat)
OTHER_SOURCES = [
    "yuk_markazi_gruupa",
    "yuk_markaz_uzbekistan",
    "Buxoro_yuk_markaz",
    "TrallerVodiy",
    "uhxjccxyxjcufhhh",
    "yukmarkazi_ref_tent_fura",
    "fura_furachilar_yukmarkazi_rasmi",
    "tanaryukl",
    "Tralleruzb",
    "anvarchik_93",
    "yukgruppa_dunyo",
    "yukmarkazi_2022",
    "YUKmarkazi_yuklar_shopirlar",
    "Buxoro_Toshkent_yuktashish",
    "isuzigrupa",
    "Yukmarkazi_labochilar",
    "dispetcher_uz_yuklar",
    "Samosval_Tonar",
    "Surxondaryoyukmarkazi",
    "yuk_markazi_mahalliy_yuklar",
    "yuk_markazi_mahalliy",
    "namangan_toshkent_yuk_markazi",
    "logika86",
    "friendslogisticians",
    "YUK_trans_Uzbb",
    "shafiyorlar",
    "yuk_tashish_markazlari",
    "shopirlarxorazimsamarqand",
    "surxondaryoyukmarkazz",
]

ALL_SOURCES = [PRIMARY_SOURCE] + OTHER_SOURCES
ALL_SOURCES_LC = {s.lower(): s for s in ALL_SOURCES}


# ===================== O'ZBEKISTON HUDUDI FILTRI =====================
# Chet el shaharlari / davlatlari ildizlari. So'z shu ildiz bilan boshlansa —
# yuk O'zbekiston hududidan emas deb hisoblanadi va kanalga tashlanmaydi.
FOREIGN_STEMS = (
    # Rossiya
    "rossiy", "rossia", "russia", "russian", "moskv", "москв", "piter",
    "sankt", "spb", "peterburg", "novosib", "yekaterinb", "kazan", "samara",
    "saratov", "volgograd", "ivanov", "sterlitamak", "челябин", "omsk",
    "krasnodar", "rostov", "tyumen", "perm", "nizhniy", "tula", "bryansk",
    "smolensk", "мкад", "россия", "росс", "ufa", "махачкал", "дагестан",
    # Qozog'iston
    "qozog", "qozoq", "kazax", "kazakh", "shymkent", "chimkent", "almat",
    "astana", "aktobe", "atyrau", "алмат", "астан", "шимкент", "чимкент",
    "қозоғ", "қозоқ", "казақ", "павлодар", "semey", "karaganda",
    # Turkiya
    "turkiy", "turkiye", "istanbul", "турки", "стамбул", "ankar",
    # Boshqa davlatlar
    "gruzi", "georgia", "ozarbay", "azerbay", "baku", "moldov", "kyrgyz",
    "qirgiz", "qirg", "tojik", "tajik", "todjik", "todjiq", "turkman", "turkmen",
    "xitoy", "china", "erong", "yevrop", "evrop", "polsh", "poland",
    "german", "dubai", "dubay", "dubayd", "chexiy", "litva", "latviy", "estoni", "finlyand",
    "shvetsiy", "norvegi", "daniy", "golland", "belgiy", "fransiy", "france",
    "italiy", "ispaniy", "portugal", "angliy", "london", "serbiy", "ruminiy",
    "bolgariy", "vengriy", "ukrain", "belarus", "afg'on", "afgan",
    "молдов", "киргиз", "таджик", "туркменист", "туркманистон", "хитой",
    "эрон", "европа", "польш", "герман", "чехия", "литва", "латвия",
    "эстони", "финлянд", "швеци", "норвеги", "дания", "голланди", "бельги",
    "франци", "итали", "испани", "португал", "англи", "лондон", "серби",
    "румини", "болгари", "венгри", "азербай", "грузия", "украин", "беларус",
    # Kirill qo'shimchali shakllar uchun qisqa ildizlar
    "перм", "тул", "уф", "тождик", "тожик", "тоджик",
    # Qo'shimcha kirill ildizlari
    "пенз", "волгоград", "курган", "орел", "орёл", "курск",
    "липец", "тамбов", "рязан", "твер", "ярослав", "костр", "владимир",
    "калуг", "тул", "брян", "орлов", "белгород", "воронеж", "тамбов",
    "вологод", "архангел", "мурман", "карел", "коми", "ханты",
)

# O'zbek so'zlari bilan to'qnashadigan ildizlar — faqat alohida so'z yoki
# aniq qo'shimcha bilan kelganda chet el deb hisoblanadi.
COLLISION_STEMS = {
    "perm", "tula", "ufa", "daniy", "italiy", "serbiy", "turkman", "litva",
    "latviy", "estoni", "polsh", "german", "china", "baku", "перм", "тул",
    "уф", "тожик", "tojik", "qirg",
}

SUFFIXES = (
    # lotin qo'shimchalari
    "laridan", "lariga", "larini", "dagi", "dan", "ga", "ka", "qa", "da",
    "ni", "ning", "lar", "lari", "si", "i", "ya", "n", "d", "a", "e", "u",
    "o", "ym", "im",
    # kirill qo'shimchalari
    "ларидан", "ларига", "ларини", "даги", "дан", "га", "ка", "қа", "да",
    "ни", "нинг", "лар", "лари", "си", "и", "я", "н", "д", "а", "е", "у",
    "о", "ым", "им", "ы", "адан", "адиган", "истон", "истондан", "iston",
    "istonlik", "ия", "иядан",
)

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'’\-]+")
_SORTED_STEMS = sorted(FOREIGN_STEMS, key=len, reverse=True)


def _stem_matches(word: str, stem: str) -> bool:
    if not word.startswith(stem):
        return False
    if stem in COLLISION_STEMS:
        rest = word[len(stem):]
        return rest == "" or rest in SUFFIXES
    return True


def is_foreign_cargo(text: str) -> bool:
    """Yuk O'zbekiston hududidan tashqarida bo'lsa True qaytaradi."""
    if not text:
        return False
    for raw in _WORD_RE.findall(text):
        w = raw.strip("-'’").lower()
        if len(w) < 3:
            continue
        for stem in _SORTED_STEMS:
            if _stem_matches(w, stem):
                return True
    return False


def is_uzbek_cargo(text: str) -> bool:
    """Yuk O'zbekiston hududida bo'lsa True qaytaradi."""
    if not ONLY_UZBEKISTAN:
        return True
    if not text or not text.strip():
        return False
    # Chet el manzili aniq ko'rinsa — rad etamiz.
    if is_foreign_cargo(text):
        return False
    return True


GREETING_RE = re.compile(
    r"^\s*(assalomu\s*alaykum|asalomu\s*alaykum|assalom|salom)\b", re.I
)
PHONE_RE = re.compile(
    r"(?:\+?998[\s\-]?\d{2}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}|\b\d{9}\b)"
)
ROUTE_RE = re.compile(
    r"\b(Toshkent|Samarqand|Buxoro|Andijon|Farg'ona|Fargona|Namangan|Qarshi|"
    r"Navoiy|Jizzax|Guliston|Termiz|Urganch|Xorazm|Nukus|Angren|Qo'qon|Quva|"
    r"Chust|Denov|Sherobod|Qashqadaryo|Surxondaryo|Sirdaryo|Buxoro|Marg'ilon|"
    r"Kokand|Chirchiq|Olmaliq|Bekobod|Zarafshon|Xiva|Kattaqo'rg'on|Shahrisabz)\b",
    re.I,
)
BAD_PHRASES = (
    # --- Reklama va kanalga chaqiruvlar ---
    "reklama",
    "aksiya",
    "chegirma",
    "skidka",
    "obuna bo'ling",
    "obuna bo‘ling",
    "kanalga o'ting",
    "kanalga o‘ting",
    "guruhga qo'shiling",
    "guruhga qo‘shiling",
    "vip guruh",
    "taqiqlangan",
    "admin",
    "http://",
    "https://",
    "t.me/",
    "diip.uz",
    "ilovada ko'rish",
    "ilovada ko‘rish",
    # --- Guruhga odam qo'shish botlari ---
    "lorry",
    "лорри",
    "lorry_filter_bot",
    "yuk top bot",
    "odam qo'shing",
    "odam qo‘shing",
    "odam qo'shishingiz",
    "odam qo‘shishingiz",
    "guruhda yozish uchun",
    "yozish uchun guruhga",
    "qo'shdingiz:",
    "qo‘shdingiz:",
    "odam qo'shishni o'chirish",
    "odam qo‘shishni o'chirish",
    "hisoblaydi",
    "imtiyoz berish",
    "men qo'shdim",
    "men qo‘shdim",
    "robot failed",
    "not a manager",
    "delete link",
    "/guruh",
    # --- Moliyaviy firibgarlik ---
    "usdt",
    "inr",
    "deposit",
    "make money",
    "whatsapp",
    "join my channel",
    "fraudulent fund",
    "mixed funds",
    "stock funds",
    "pul ishlash",
    "stavka",
    "kazino",
    "1xbet",
    "kredit",
    "mikroqarz",
    "pulini chiqarilmayotgan",
    # --- Kurs / darslik reklamasi ---
    "kurs",
    "darslik",
    "logistika o'rganib",
    "logistika o‘rganib",
    # --- Boshqa shovqin ---
    "akumulyator",
    "аккумулятор",
    "uzatilgan",
    "quyidagidan",
    "quyidagicha",
    "bo'sh moshina",
    "yuk bo'lmasa",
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
    # Faqat YANGI xabarlarni kuzatish uchun: ko'rilgan (manba, xabar_id) juftlari.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS seen_msgs (
            source TEXT,
            msg_id INTEGER,
            created_at INTEGER,
            PRIMARY KEY (source, msg_id)
        )
        """
    )
    # Har bir manba uchun "suv chizig'i" — bundan katta ID lar yangi hisoblanadi.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS source_watermark (
            source TEXT PRIMARY KEY,
            last_msg_id INTEGER DEFAULT 0,
            updated_at INTEGER DEFAULT 0
        )
        """
    )
    # To'lov cheklari: foydalanuvchi chek tashlaganda 'pending' holatida yoziladi.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            plan TEXT,
            days INTEGER,
            price INTEGER,
            status TEXT DEFAULT 'pending',
            created_at INTEGER
        )
        """
    )
    conn.commit()
    return conn


db = init_db()


def grant_trial(user_id: int, hours: int = 48) -> None:
    """48 soatlik bepul limitni beradi (faqat bir marta)."""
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


def extend_limit(user_id: int, days: int) -> int:
    """To'lovdan keyin limitni uzaytiradi. Yangi tugash vaqtini qaytaradi."""
    now_ts = int(datetime.now(timezone.utc).timestamp())
    row = db.execute(
        "SELECT expires_at FROM users WHERE user_id=?", (user_id,)
    ).fetchone()
    base = row[0] if row and row[0] > now_ts else now_ts
    exp = base + days * 86400
    db.execute(
        """
        INSERT INTO users (user_id, expires_at, in_channel)
        VALUES (?, ?, 0)
        ON CONFLICT(user_id) DO UPDATE SET expires_at = ?
        """,
        (user_id, exp, exp),
    )
    db.commit()
    return exp


def get_user(user_id: int):
    return db.execute(
        "SELECT expires_at, in_channel FROM users WHERE user_id=?", (user_id,)
    ).fetchone()


def has_active_limit(user_id: int) -> bool:
    row = get_user(user_id)
    now_ts = int(datetime.now(timezone.utc).timestamp())
    return bool(row and row[0] > now_ts)


async def is_channel_member(user_id: int) -> bool:
    """Foydalanuvchi kanalda a'zomi — Telegramdan tekshiradi."""
    try:
        member = await bot.get_chat_member(TARGET_CHANNEL_ID, user_id)
        status = getattr(member, "status", "")
        return status in ("member", "administrator", "creator")
    except TelegramAPIError as e:
        logger.warning("A'zolikni tekshirib bo'lmadi (%s): %s", user_id, e)
        return False


def set_in_channel(user_id: int, value: int) -> None:
    db.execute(
        "UPDATE users SET in_channel=? WHERE user_id=?", (value, user_id)
    )
    db.commit()


async def kick_from_channel(user_id: int) -> bool:
    """Foydalanuvchini kanaldan chiqaradi. Bot administrator bo'lishi shart.

    Telegram'da to'g'ridan-to'g'ri "chiqarish" yo'q, shuning uchun ban qilib
    darhol unban qilamiz: foydalanuvchi kanaldan chiqadi, lekin qayta qo'shilish
    huquqidan mahrum bo'lmaydi.
    """
    try:
        await bot.ban_chat_member(TARGET_CHANNEL_ID, user_id)
        await bot.unban_chat_member(TARGET_CHANNEL_ID, user_id, only_if_banned=True)
        logger.info("Limit tugadi, kanaldan chiqarildi: %s", user_id)
        return True
    except TelegramBadRequest as e:
        logger.warning("Kanaldan chiqarib bo'lmadi (%s): %s", user_id, e)
        return False
    except TelegramAPIError as e:
        logger.warning("Kanaldan chiqarishda xato (%s): %s", user_id, e)
        return False


def expired_users() -> list[int]:
    """Limiti tugagan barcha foydalanuvchilar (kanaldan chiqarilishi kerak).

    `in_channel` sharti yo'q: eski a'zolar bazada 0 bo'lib qolgan bo'lishi
    mumkin, lekin ular kanalda turibdi. Chiqarishdan keyin in_channel=0
    o'rnatiladi, shunda ro'yxatdan tushib qoladi.
    """
    now_ts = int(datetime.now(timezone.utc).timestamp())
    rows = db.execute(
        """
        SELECT user_id FROM users
        WHERE expires_at > 0 AND expires_at <= ? AND in_channel = 0
        """,
        (now_ts,),
    ).fetchall()
    return [int(r[0]) for r in rows]


async def expire_checker_loop() -> None:
    """Har 1 daqiqada limiti tugaganlarni kanaldan chiqaradi."""
    while True:
        await asyncio.sleep(60)
        try:
            for uid in expired_users():
                if await kick_from_channel(uid):
                    set_in_channel(uid, 0)
                    try:
                        await bot.send_message(
                            uid,
                            "⏳ <b>Bepul 48 soatlik limitingiz tugadi.</b>\n\n"
                            "Shu sababli kanaldan chiqarildingiz.\n"
                            "Botdagi limitingiz ham to'xtatildi.\n\n"
                            "Davom etish uchun tarif tanlab to'lov qiling —\n"
                            "to'lov tasdiqlangach kanalga qayta qo'shilasiz:",
                            reply_markup=limit_expired_kb(),
                        )
                    except TelegramAPIError:
                        pass
        except Exception as e:  # noqa: BLE001
            logger.warning("Limit tekshiruvida xato: %s", e)


def _normalize_hash(text: str) -> str:
    cleaned = re.sub(
        r"^(?:assalomu\s*alaykum[!.,\s]*|🚚\s*)+", "", text.lower(), flags=re.I
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return hashlib.md5(cleaned.encode("utf-8")).hexdigest()


def _phone_hash(text: str) -> Optional[str]:
    """Telefon raqami bo'yicha hash — bir xil yuk qayta e'lon qilinsa tutadi."""
    phone = normalize_phone(text)
    if not phone:
        return None
    return hashlib.md5(("tel:" + phone).encode("utf-8")).hexdigest()


# --- YANGI xabarlar kuzatuvi ---------------------------------------------
# Bot ishga tushganda mavjud xabarlar "ko'rilgan" deb belgilanadi, shunda
# eski yuklar kanalga tushmaydi. Faqat shundan keyin kelganlari o'tadi.
BOT_STARTED_AT = int(datetime.now(timezone.utc).timestamp())


def mark_source_seen(source: str, msg_id: int) -> None:
    db.execute(
        "INSERT OR IGNORE INTO seen_msgs (source, msg_id, created_at) VALUES (?, ?, ?)",
        (source, msg_id, BOT_STARTED_AT),
    )


def mark_source_seen_many(source: str, msg_ids) -> None:
    if not msg_ids:
        return
    db.executemany(
        "INSERT OR IGNORE INTO seen_msgs (source, msg_id, created_at) VALUES (?, ?, ?)",
        [(source, mid, BOT_STARTED_AT) for mid in msg_ids],
    )
    db.commit()


def is_source_seen(source: str, msg_id: int) -> bool:
    row = db.execute(
        "SELECT 1 FROM seen_msgs WHERE source=? AND msg_id=?", (source, msg_id)
    ).fetchone()
    return row is not None


def get_watermark(source: str) -> int:
    """Manba uchun saqlangan eng katta xabar ID'si."""
    row = db.execute(
        "SELECT last_msg_id FROM source_watermark WHERE source=?", (source,)
    ).fetchone()
    return int(row[0]) if row and row[0] else 0


def set_watermark(source: str, last_msg_id: int) -> None:
    now_ts = int(datetime.now(timezone.utc).timestamp())
    db.execute(
        """
        INSERT INTO source_watermark (source, last_msg_id, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(source) DO UPDATE SET
            last_msg_id = MAX(source_watermark.last_msg_id, excluded.last_msg_id),
            updated_at  = excluded.updated_at
        """,
        (source, last_msg_id, now_ts),
    )
    db.commit()


async def prime_new_only() -> None:
    """Ishga tushishda har bir manbadagi BARCHA mavjud xabarlarni belgilaydi.

    Shu tufayli bot ishga tushgandan oldin yozilgan eski yuklar kanalga
    tushmaydi — faqat yangi kelganlari o'tadi. Har bir kanalning eng katta
    xabar ID'si 'suv chizig'i' sifatida saqlanadi.
    """
    for uname in ALL_SOURCES:
        try:
            entity = await client.get_entity(uname)
            max_id = 0
            count = 0
            # Kanal bo'lsa — oxirgi xabarlarni o'qib, eng katta ID ni topamiz.
            async for m in client.iter_messages(entity, limit=200):
                count += 1
                if m.id > max_id:
                    max_id = m.id
            if max_id:
                set_watermark(uname.lower(), max_id)
                logger.info(
                    "Suv chizig'i o'rnatildi: @%s -> #%d (%d ta xabar ko'rildi)",
                    uname, max_id, count,
                )
            else:
                logger.info("Manba bo'sh: @%s", uname)
        except Exception as e:  # noqa: BLE001
            logger.warning("Manbani tayyorlab bo'lmadi @%s: %s", uname, e)
    db.commit()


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
    """Faqat QISQA, chiroyli yozilgan bittalik e'lonlarni qabul qiladi.

    Uzun e'lonlar (2 qatordan ko'p), reklama va sarlavhali "obzor" postlari
    tashlanmaydi. Yuk bo'lishi shart: matnda "yuk" so'zi yoki telefon raqami
    bo'lishi kerak.
    """
    if not raw_text:
        return None

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    # 2 qatordan ko'p — uzun e'lon, tashlanadi.
    if not lines or len(lines) > 2:
        return None

    joined = re.sub(r"\s+", " ", " ".join(lines)).strip()

    # Sarlavha/kanal nomi bilan boshlanadigan postlar — tashlanadi.
    if joined.upper().startswith(("TRASSA", "YUK BOR", "YUKLAR")):
        return None

    low = joined.lower()
    if len(joined) < 10 or len(joined) > MAX_MSG_LEN:
        return None

    if any(bad in low for bad in BAD_PHRASES):
        return None

    # Yuk haqida ekanligi ko'rinishi shart.
    if "yuk" not in low and not PHONE_RE.search(joined):
        return None

    # FAQAT O'ZBEKISTON: chet el manzili bo'lsa tashlanadi.
    if not is_uzbek_cargo(joined):
        return None

    return _polish_cargo(joined)


def _polish_cargo(joined: str) -> str:
    """Matnni chiroyli ko'rinishga keltiradi: bitta salom + emoji."""
    # Ortiqcha emoji va bo'sh joylarni tozalaymiz.
    text = re.sub(r"\s+", " ", joined).strip(" -–—•|")
    text = re.sub(r"^[🚚📦📍📞✅🔥❗️⚠️]+\s*", "", text).strip()
    # Matn ichidagi takroriy belgilarni ham tozalaymiz.
    text = re.sub(r"[🚚📦]+\s*", "", text).strip()

    # Salomlashishni birxillashtiramiz.
    text = GREETING_RE.sub("", text, count=1).strip(" ,!:;-–—")
    if text:
        text = text[0].upper() + text[1:]

    return f"Assalomu alaykum!\n🚚 {text}" if text else "Assalomu alaykum!"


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

    # Telefon bo'yicha ham dublikatni tekshiramiz.
    ph = _phone_hash(formatted)
    if ph and db.execute("SELECT 1 FROM sent_hashes WHERE msg_hash=?", (ph,)).fetchone():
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

# Foydalanuvchi oxirgi tanlagan tarif (chek kelganda qaysi tarif ekanini bilish uchun)
last_plan: dict[int, str] = {}


def main_menu_kb():
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
    kb.row(types.InlineKeyboardButton(text="💳 1 haftalik — 15 000 so'm", callback_data="plan_7d"))
    kb.row(types.InlineKeyboardButton(text="💳 1 oylik — 55 000 so'm", callback_data="plan_30d"))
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
    if not message.from_user:
        return
    uid = message.from_user.id

    # Avval kanal a'zoligini tekshiramiz.
    member = await is_channel_member(uid)
    if member:
        set_in_channel(uid, 1)
        row = get_user(uid)
        # Limitni faqat bir marta beramiz.
        if not row or row[0] <= 0:
            grant_trial(uid, hours=48)
            await message.answer(
                "🎁 <b>Sizga 48 soatlik bepul limit berildi!</b>\n\n"
                "Yuklarni ko'rish uchun pastdagi tugmalardan foydalaning.",
                reply_markup=main_menu_kb(),
            )
        else:
            await message.answer(
                "👋 Xush kelibsiz!\n\nPastdagi tugmalardan foydalaning.",
                reply_markup=main_menu_kb(),
            )
        return

    # A'zo emas — faqat kanalga kirish tugmasi ko'rinadi.
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
    await message.answer(
        "🔒 <b>Botdan foydalanish uchun avval kanalga qo'shiling.</b>\n\n"
        "Kanalga qo'shilganingizdan keyin <b>48 soatlik bepul limit</b> beriladi.\n"
        "Keyin /start buyrug'ini qayta yuboring.",
        reply_markup=kb.as_markup(),
    )


def limit_expired_kb():
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="💳 1 haftalik — 15 000 so'm", callback_data="plan_7d"))
    kb.row(types.InlineKeyboardButton(text="💳 1 oylik — 55 000 so'm", callback_data="plan_30d"))
    return kb.as_markup()


@dp.message(Command("add"))
async def cmd_admin_add_limit(message: types.Message):
    """Admin buyrug'i: /add <user_id> <kun> — pulli limitni yoqadi."""
    if not message.from_user or (ADMIN_ID and message.from_user.id != ADMIN_ID):
        return
    parts = (message.text or "").split()
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("Foydalanish: <code>/add USER_ID KUN</code>\nMasalan: <code>/add 123456789 7</code>")
        return
    target_uid = int(parts[1])
    days = int(parts[2])
    extend_limit(target_uid, days=days)
    await message.answer(f"✅ <code>{target_uid}</code> foydalanuvchiga <b>{days} kunlik</b> limit qo'shildi.")
    try:
        kb = InlineKeyboardBuilder()
        kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
        await bot.send_message(
            target_uid,
            f"✅ <b>To'lovingiz tasdiqlandi!</b>\n\n"
            f"Sizga <b>{days} kunlik</b> limit yoqildi.\n"
            "Kanalga qo'shilish uchun pastdagi tugmani bosing:",
            reply_markup=kb.as_markup(),
        )
    except TelegramAPIError:
        pass


@dp.callback_query(F.data == "join_channel")
async def cb_join_channel(cb: types.CallbackQuery):
    uid = cb.from_user.id
    row = get_user(uid)
    # 48 soatlik bepul limiti tugagan bo'lsa, pulli tarif to'lamaguncha kiritmaymiz.
    if row and row[0] > 0 and not has_active_limit(uid):
        await cb.answer("Limitingiz tugagan!", show_alert=True)
        await cb.message.answer(
            "⏳ <b>Limitingiz tugagan.</b>\n\n"
            "Kanalga qayta qo'shilish uchun tarif tanlab to'lov qiling:",
            reply_markup=limit_expired_kb(),
        )
        return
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
    kb.row(types.InlineKeyboardButton(text="✅ A'zo bo'ldim", callback_data="check_member"))
    await cb.answer()
    await cb.message.answer(
        "Kanalga kirish havolasi:\n\n"
        "Qo'shilgandan keyin <b>«A'zo bo'ldim»</b> tugmasini bosing.",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data == "check_member")
async def cb_check_member(cb: types.CallbackQuery):
    uid = cb.from_user.id
    await cb.answer()
    if not await is_channel_member(uid):
        kb = InlineKeyboardBuilder()
        kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
        await cb.message.answer(
            "❌ Siz hali kanalga qo'shilmadingiz.\n\n"
            "Avval kanalga qo'shiling, keyin qayta urinib ko'ring.",
            reply_markup=kb.as_markup(),
        )
        return

    set_in_channel(uid, 1)
    row = get_user(uid)
    if not row or row[0] <= 0:
        grant_trial(uid, hours=48)
        await cb.message.answer(
            "🎁 <b>Sizga 48 soatlik bepul limit berildi!</b>\n\n"
            "Yuklarni ko'rish uchun pastdagi tugmalardan foydalaning.",
            reply_markup=main_menu_kb(),
        )
    else:
        await cb.message.answer(
            "✅ Kanalga qo'shildingiz!\n\nPastdagi tugmalardan foydalaning.",
            reply_markup=main_menu_kb(),
        )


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
    uid = cb.from_user.id
    row = get_user(uid)
    now_ts = int(datetime.now(timezone.utc).timestamp())
    await cb.answer()

    # Avval kanal a'zoligini tekshiramiz.
    if not await is_channel_member(uid):
        kb = InlineKeyboardBuilder()
        kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
        await cb.message.answer(
            "🔒 Kanalda a'zo emassiz.\n\n"
            "Botdan foydalanish uchun kanalga qo'shiling.",
            reply_markup=kb.as_markup(),
        )
        return

    if not row or row[0] <= now_ts:
        await cb.message.answer(
            "⏳ <b>Bepul limitingiz tugadi.</b>\n\n"
            "Davom etish uchun tarif tanlang:",
            reply_markup=limit_expired_kb(),
        )
        return

    rem = timedelta(seconds=row[0] - now_ts)
    hours = int(rem.total_seconds() // 3600)
    minutes = int((rem.total_seconds() % 3600) // 60)
    if hours >= 1:
        left = f"{hours} soat {minutes} daqiqa"
    else:
        left = f"{minutes} daqiqa"
    await cb.message.answer(f"⏳ Faol limitingiz: <b>{left}</b> qoldi.")


@dp.callback_query(F.data.startswith("plan_"))
async def cb_plan(cb: types.CallbackQuery):
    t = TARIFFS.get(cb.data)
    await cb.answer()
    if not t:
        return
    last_plan[cb.from_user.id] = cb.data
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(
        text=f"✅ {t['price']:,} so'm to'ladim".replace(",", " "),
        callback_data=f"paid_{cb.data}",
    ))
    await cb.message.answer(
        f"💳 <b>{t['label']} — {t['price']:,} so'm</b>\n\n".replace(",", " ")
        + "Quyidagi kartaga o'tkazing:\n\n"
        f"<code>{CARD_NUMBER}</code>\n"
        f"👤 {CARD_OWNER}\n\n"
        "To'lovni amalga oshirgach <b>chek (skrinshot)ni shu botga yuboring</b>.",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("paid_"))
async def cb_paid(cb: types.CallbackQuery):
    plan = cb.data[len("paid_"):]
    t = TARIFFS.get(plan)
    await cb.answer()
    if not t:
        return
    await cb.message.answer(
        "📸 <b>Endi chekni yuboring.</b>\n\n"
        f"Tarif: <b>{t['label']}</b>\n"
        "Chek (skrinshot) ni shu botga rasm qilib yuboring — "
        "admin tekshirib tasdiqlaydi."
    )


@dp.message(F.photo | F.document)
async def on_receipt(message: types.Message):
    """Foydalanuvchi chek (skrinshot) tashlaganda adminga yuboradi."""
    if not message.from_user:
        return
    uid = message.from_user.id
    row = get_user(uid)
    now_ts = int(datetime.now(timezone.utc).timestamp())

    # Faqat limiti tugagan yoki limiti yo'q foydalanuvchi chek tashlaydi.
    if row and row[0] > now_ts:
        await message.answer(
            "✅ Sizda faol limit bor — to'lov shart emas.\n\n"
            "Yuklarni ko'rishda davom eting."
        )
        return

    if not ADMIN_ID:
        await message.answer(
            "⚠️ To'lov qabul qilish sozlanmagan (ADMIN_ID yo'q).\n"
            "Admin bilan bog'laning."
        )
        return

    # Oxirgi tanlangan tarifni topamiz (bo'lmasa — 1 haftalik).
    plan = last_plan.get(uid) or "plan_7d"
    t = TARIFFS.get(plan) or TARIFFS["plan_7d"]

    db.execute(
        """
        INSERT INTO payments (user_id, plan, days, price, status, created_at)
        VALUES (?, ?, ?, ?, 'pending', ?)
        """,
        (uid, plan, t["days"], t["price"], now_ts),
    )
    db.commit()
    pid = db.execute("SELECT last_insert_rowid()").fetchone()[0]

    kb = InlineKeyboardBuilder()
    kb.row(
        types.InlineKeyboardButton(
            text="✅ Pul tushdi — limitni yoqish",
            callback_data=f"payok_{pid}",
        )
    )
    uname = f"@{message.from_user.username}" if message.from_user.username else "—"
    caption = (
        "🧾 <b>YANGI TO'LOV CHEKI</b>\n\n"
        f"👤 Foydalanuvchi: {html.escape(message.from_user.full_name)}\n"
        f"🔗 Username: {uname}\n"
        f"🆔 <code>{uid}</code>\n\n"
        f"💳 Tarif: <b>{t['label']}</b>\n"
        f"💰 Summa: <b>{t['price']:,} so'm</b>\n\n".replace(",", " ")
        + "Kartaga pul tushgan bo'lsa, pastdagi tugmani bosing."
    )

    try:
        if message.photo:
            await bot.send_photo(
                ADMIN_ID, message.photo[-1].file_id,
                caption=caption, reply_markup=kb.as_markup(),
            )
        else:
            await bot.send_document(
                ADMIN_ID, message.document.file_id,
                caption=caption, reply_markup=kb.as_markup(),
            )
    except TelegramAPIError as e:
        logger.warning("Chekni adminga yuborib bo'lmadi: %s", e)
        await message.answer("⚠️ Chekni yuborishda xato. Admin bilan bog'laning.")
        return

    await message.answer(
        "📨 <b>Chekingiz adminga yuborildi.</b>\n\n"
        "Admin kartaga pul tushganini tekshirib tasdiqlaydi —\n"
        "shundan keyin kanalga qo'shilish tugmasi faollashadi."
    )


@dp.callback_query(F.data.startswith("payok_"))
async def cb_pay_ok(cb: types.CallbackQuery):
    """Admin 'Pul tushdi' tugmasini bosganda limit yoqiladi."""
    if ADMIN_ID and cb.from_user.id != ADMIN_ID:
        await cb.answer("Bu tugma faqat admin uchun.", show_alert=True)
        return

    try:
        pid = int(cb.data[len("payok_"):])
    except ValueError:
        await cb.answer("Xato.", show_alert=True)
        return

    pay = db.execute(
        "SELECT user_id, plan, days, price, status FROM payments WHERE id=?",
        (pid,),
    ).fetchone()
    if not pay:
        await cb.answer("To'lov topilmadi.", show_alert=True)
        return
    uid, plan, days, price, status = pay
    if status == "paid":
        await cb.answer("Bu to'lov allaqachon tasdiqlangan.", show_alert=True)
        return

    db.execute("UPDATE payments SET status='paid' WHERE id=?", (pid,))
    db.commit()
    extend_limit(uid, days=int(days))

    await cb.answer("✅ Limit yoqildi!")
    try:
        await cb.message.edit_caption(
            caption=(cb.message.caption or "") + "\n\n✅ <b>TASDIQLANDI</b>",
            reply_markup=None,
        )
    except TelegramAPIError:
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except TelegramAPIError:
            pass

    t = TARIFFS.get(plan) or {"label": plan}
    kb = InlineKeyboardBuilder()
    kb.row(types.InlineKeyboardButton(text="📺 Kanalga kirish", callback_data="join_channel"))
    try:
        await bot.send_message(
            uid,
            f"✅ <b>To'lovingiz tasdiqlandi!</b>\n\n"
            f"Tarif: <b>{t['label']}</b>\n\n"
            "Endi kanalga qo'shilish tugmasini bosing — "
            "so'rovingiz avtomatik tasdiqlanadi.",
            reply_markup=kb.as_markup(),
        )
    except TelegramAPIError as e:
        logger.warning("Tasdiq xabarini yuborib bo'lmadi (%s): %s", uid, e)


@dp.chat_join_request()
async def on_join_request(req: types.ChatJoinRequest):
    if req.chat.id != TARGET_CHANNEL_ID:
        return
    uid = req.from_user.id
    row = get_user(uid)
    now_ts = int(datetime.now(timezone.utc).timestamp())
    had_limit = bool(row and row[0] > 0)

    # 1) Limiti tugagan va hali to'lov qilmagan — so'rovni rad etamiz.
    if had_limit and not has_active_limit(uid):
        try:
            await bot.decline_chat_join_request(TARGET_CHANNEL_ID, uid)
        except TelegramAPIError:
            pass
        try:
            await bot.send_message(
                uid,
                "⏳ <b>48 soatlik bepul limitingiz tugagan.</b>\n\n"
                "Kanalga qayta qo'shilish uchun pulli tarif tanlab to'lov qiling:\n"
                "to'lov tasdiqlangach kanalga qayta qo'shilasiz.",
                reply_markup=limit_expired_kb(),
            )
        except TelegramAPIError:
            pass
        return

    # 2) To'lov qilingan (faol limit) yoki birinchi marta kelgan — qabul qilamiz.
    try:
        await bot.approve_chat_join_request(TARGET_CHANNEL_ID, uid)
        set_in_channel(uid, 1)
        if not had_limit:
            grant_trial(uid, hours=48)
            try:
                await bot.send_message(
                    uid,
                    "🎁 <b>Kanalga qo'shildingiz!</b>\n\n"
                    "Sizga <b>48 soatlik bepul limit</b> berildi.\n"
                    "Yuklarni ko'rishni boshlashingiz mumkin.",
                    reply_markup=main_menu_kb(),
                )
            except TelegramAPIError:
                pass
        else:
            try:
                rem = timedelta(seconds=row[0] - now_ts)
                kun = max(1, rem.days)
                await bot.send_message(
                    uid,
                    f"✅ <b>To'lovingiz tasdiqlandi — kanalga qo'shildingiz!</b>\n\n"
                    f"Faol limitingiz: <b>~{kun} kun</b> qoldi.\n"
                    "Yuklarni ko'rishni boshlashingiz mumkin.",
                    reply_markup=main_menu_kb(),
                )
            except TelegramAPIError:
                pass
    except TelegramBadRequest as e:
        logger.warning("Join request tasdiqlanmadi: %s", e)


# ===================== TELETHON + DARHOL YUBORISH =====================
client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)


async def publish_cargo_now(src: str, msg_text: str, source_url: str) -> bool:
    """Yangi yuk kelganda kutmasdan darhol kanalga yuboradi."""
    msg_hash = _normalize_hash(msg_text)
    if db.execute("SELECT 1 FROM sent_hashes WHERE msg_hash=?", (msg_hash,)).fetchone():
        return False

    ph = _phone_hash(msg_text)
    if ph and db.execute("SELECT 1 FROM sent_hashes WHERE msg_hash=?", (ph,)).fetchone():
        return False

    if not is_uzbek_cargo(msg_text):
        logger.info("Chet el yuki tashlandi (manba=@%s)", src)
        return False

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
        if ph:
            db.execute(
                "INSERT OR IGNORE INTO sent_hashes (msg_hash, created_at) VALUES (?, ?)",
                (ph, now_ts),
            )
        db.execute(
            """
            INSERT OR REPLACE INTO posts (chat_id, msg_id, source_url, phone, status)
            VALUES (?, ?, ?, ?, 'new')
            """,
            (TARGET_CHANNEL_ID, sent.message_id, source_url, phone),
        )
        db.commit()
        logger.info("Darhol kanalga yuborildi (manba=@%s)", src)
        return True
    except TelegramAPIError as e:
        logger.error("Kanalga yuborishda xato (@%s): %s", src, e)
        return False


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

    key = ALL_SOURCES_LC.get(uname.lstrip("@").lower())
    if not key:
        return

    msg_id = getattr(event.message, "id", None)
    if not msg_id:
        return

    # FAQAT YANGI xabar: kanal uchun saqlangan "suv chizig'idan" katta ID bo'lishi shart.
    watermark = get_watermark(key)
    if msg_id <= watermark:
        return

    if is_source_seen(key, msg_id):
        return
    mark_source_seen(key, msg_id)
    set_watermark(key, msg_id)

    formatted = clean_short_cargo(event.raw_text or "")
    if not formatted:
        logger.debug("Filtrdan o'tmadi: @%s", uname)
        return

    source_url = build_source_url(uname, msg_id)
    await publish_cargo_now(key, formatted, source_url)


async def main() -> None:
    global BOT_USERNAME
    me = await bot.get_me()
    BOT_USERNAME = me.username or ""

    await client.start()
    logger.info("Telethon ishga tushdi. Jami manbalar: %d ta", len(ALL_SOURCES))

    # Bot kanalda administrator bo'lishi shart — limit tugaganlarni chiqarish uchun.
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(TARGET_CHANNEL_ID, me.id)
        if getattr(member, "status", "") != "administrator":
            logger.warning(
                "DIQQAT: bot kanalda administrator emas! "
                "Limit tugagan foydalanuvchilar avtomatik chiqarilmaydi."
            )
    except TelegramAPIError as e:
        logger.warning("Administratorlikni tekshirib bo'lmadi: %s", e)

    # Har bir manba uchun "suv chizig'i" o'rnatamiz — eski yuklar o'tmaydi.
    await prime_new_only()

    expire_task = asyncio.create_task(expire_checker_loop())
    try:
        await dp.start_polling(bot)
    finally:
        expire_task.cancel()
        await client.disconnect()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
