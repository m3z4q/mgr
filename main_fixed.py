"""TITAN CHANNEL MANAGER - MongoDB edition
Python 3.12+ | python-telegram-bot 22.x | PyMongo

Notes:
- Telegram Bot API cannot pause a broadcast channel. Night mode deletes incoming posts.
- The bot can only moderate channels it is connected to and has admin permissions in.
- /broadcast sends to channels saved in this bot's MongoDB, not every channel on Telegram.
"""

import asyncio
import html
import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from pymongo import MongoClient, ASCENDING
from pymongo.errors import PyMongoError
from telegram import Update, InlineKeyboardButton as _TelegramInlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "9104303812:AAGwsItsn6A4ToOldhOBx_GiHbOd8WqlcJk").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "9113989281") or 0)
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb+srv://johanna9312_db_user:pxor7z8ZjctQip3U@cluster0.msitx0g.mongodb.net/").strip()
MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "titan_channel_manager")
TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Kolkata")
FORCE_JOIN_PUBLIC = os.getenv("FORCE_JOIN_PUBLIC", "@chnlmgrupdates").strip()       # @publicchannel
FORCE_JOIN_PRIVATE_ID = os.getenv("FORCE_JOIN_PRIVATE_ID", "-1003959166728").strip() # -100123...
FORCE_JOIN_PRIVATE_LINK = os.getenv("FORCE_JOIN_PRIVATE_LINK", "https://t.me/+HmlPzZHACB0wOTZl").strip()
NIGHT_IMAGE_URL = "https://img-mom.bitibiti.workers.dev/img/AgACAgUAAxkBAAKamGsaOT4tElPRpfUCQFwYwliDiViQAALDE2sbvkTRVO9aIymm7hyQAQADAgADeQADPQQ"
DEVELOPER = "@contacttitan"

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("titan-manager")

client = None
DB = None
users = channels = settings = words = scheduled = counters = None
MEDIA_TYPES = {"photo", "video", "animation", "sticker", "audio", "voice", "document"}
DELETE_OPTIONS = {"30m": 1800, "6h": 21600, "24h": 86400}

# Native Telegram button colors require Bot API 9.4 and python-telegram-bot 22.7+.
def InlineKeyboardButton(text, *args, **kwargs):
    if "style" not in kwargs:
        label = str(text).lower()
        callback = str(kwargs.get("callback_data", "")).lower()
        if any(x in label for x in ("delete", "remove", "off", "cancel", "🔴", "❌")) or callback.endswith(":off"):
            kwargs["style"] = "danger"
        elif any(x in label for x in ("connect", "add", "enable", "save", "on", "🟢", "✅")):
            kwargs["style"] = "success"
        else:
            kwargs["style"] = "primary"
    return _TelegramInlineKeyboardButton(text, *args, **kwargs)

_FONT_MAP = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇",
)
def stylish(value):
    return str(value).translate(_FONT_MAP)

def quote_html(value):
    return "<blockquote>" + html.escape(str(value)) + "</blockquote>"

def main_keyboard(user_id=None):
    rows = [
        [InlineKeyboardButton("🔵 𝗖𝗢𝗡𝗡𝗘𝗖𝗧 𝗖𝗛𝗔𝗡𝗡𝗘𝗟", callback_data="m:connect"), InlineKeyboardButton("🟢 𝗠𝗬 𝗖𝗛𝗔𝗡𝗡𝗘𝗟𝗦", callback_data="m:channels")],
        [InlineKeyboardButton("🔷 𝗗𝗔𝗦𝗛𝗕𝗢𝗔𝗥𝗗", callback_data="m:panel"), InlineKeyboardButton("🟣 𝗡𝗜𝗚𝗛𝗧 𝗠𝗢𝗗𝗘", callback_data="m:night")],
        [InlineKeyboardButton("🟠 𝗔𝗨𝗧𝗢 𝗗𝗘𝗟𝗘𝗧𝗘", callback_data="m:delete"), InlineKeyboardButton("🟢 𝗙𝗜𝗟𝗧𝗘𝗥𝗦", callback_data="m:filters")],
        [InlineKeyboardButton("🔵 𝗣𝗢𝗦𝗧 𝗕𝗨𝗧𝗧𝗢𝗡𝗦", callback_data="m:buttons"), InlineKeyboardButton("🔴 𝗠𝗢𝗗𝗘𝗥𝗔𝗧𝗜𝗢𝗡", callback_data="m:moderation")],
        [InlineKeyboardButton("🟡 𝗕𝗟𝗢𝗖𝗞𝗘𝗗 𝗪𝗢𝗥𝗗𝗦", callback_data="m:words"), InlineKeyboardButton("⚪ 𝗛𝗘𝗟𝗣", callback_data="m:help")],
    ]
    if user_id == OWNER_ID:
        rows.append([InlineKeyboardButton("📣 𝗕𝗥𝗢𝗔𝗗𝗖𝗔𝗦𝗧", callback_data="m:broadcast"), InlineKeyboardButton("⭐ 𝗚𝗜𝗩𝗘 𝗣𝗥𝗘𝗠𝗜𝗨𝗠", callback_data="m:premium", style="success")])
    return InlineKeyboardMarkup(rows)


def init_db():
    global client, DB, users, channels, settings, words, scheduled, counters
    if not MONGODB_URI:
        raise SystemExit("MONGODB_URI missing. .env file mein MongoDB Atlas URI add karein.")
    client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=12000, appname="TitanChannelManager")
    client.admin.command("ping")
    DB = client[MONGODB_DATABASE]
    users, channels = DB.users, DB.channels
    settings, words = DB.settings, DB.blocked_words
    scheduled, counters = DB.scheduled_deletes, DB.counters
    users.create_index([("user_id", ASCENDING)], unique=True)
    channels.create_index([("chat_id", ASCENDING)], unique=True)
    settings.create_index([("chat_id", ASCENDING), ("key", ASCENDING)], unique=True)
    words.create_index([("chat_id", ASCENDING), ("word", ASCENDING)], unique=True)
    scheduled.create_index([("delete_at", ASCENDING)])
    log.info("MongoDB connected: %s", MONGODB_DATABASE)


def inc_counter(name, amount=1):
    counters.update_one({"_id": name}, {"$inc": {"value": amount}}, upsert=True)


def get_count(name):
    row = counters.find_one({"_id": name}) or {}
    return int(row.get("value", 0))


def register_user(user):
    if not user:
        return
    users.update_one({"user_id": user.id}, {"$set": {
        "user_id": user.id, "first_name": user.first_name or "",
        "username": user.username or "", "last_seen": int(time.time())
    }, "$setOnInsert": {"joined_at": int(time.time()), "is_premium": False}}, upsert=True)


def owner_only(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        if not u or u.id != OWNER_ID:
            if update.effective_message:
                await update.effective_message.reply_text("⛔ Ye command sirf bot owner ke liye hai.")
            return
        register_user(u)
        return await func(update, context)
    wrapper.__name__ = func.__name__
    return wrapper


def setting(chat_id, key, default=""):
    row = settings.find_one({"chat_id": int(chat_id), "key": key})
    return row.get("value", default) if row else default


def set_setting(chat_id, key, value):
    settings.update_one({"chat_id": int(chat_id), "key": key}, {"$set": {"value": str(value)}}, upsert=True)


def list_channels(user_id=None):
    query = {} if user_id == OWNER_ID else {"connected_by": int(user_id or 0)}
    return list(channels.find(query).sort("title", ASCENDING))


def channel_exists(chat_id):
    return channels.find_one({"chat_id": int(chat_id)}) is not None


def user_owns_channel(user_id, chat_id):
    if user_id == OWNER_ID:
        return channel_exists(chat_id)
    return channels.find_one({"chat_id": int(chat_id), "connected_by": int(user_id)}) is not None


def add_channel(chat, connected_by):
    is_new = not channel_exists(chat.id)
    channels.update_one({"chat_id": chat.id}, {"$set": {
        "chat_id": chat.id, "title": chat.title or str(chat.id),
        "username": chat.username or "", "connected_by": connected_by,
        "updated_at": int(time.time())
    }, "$setOnInsert": {"created_at": int(time.time())}}, upsert=True)
    if is_new:
        inc_counter("new_channels")
    return is_new


def get_words(chat_id):
    return [x["word"] for x in words.find({"chat_id": int(chat_id)})]


def get_active_channel(user_id):
    raw = setting(user_id, "active_channel", "")
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def set_active_channel(user_id, chat_id):
    set_setting(user_id, "active_channel", chat_id)


async def get_target(update, context):
    user = update.effective_user
    if not user:
        return None
    if context.args:
        try:
            cid = int(context.args[0])
            if channel_exists(cid):
                set_active_channel(user.id, cid)
                return cid
        except ValueError:
            pass
    cid = get_active_channel(user.id)
    if cid and user_owns_channel(user.id, cid):
        return cid
    await update.effective_message.reply_text("Pehle apna channel /channels se select karein ya /connect karein.")
    return None


async def ensure_bot_admin(bot, chat_id):
    me = await bot.get_me()
    member = await bot.get_chat_member(chat_id, me.id)
    return member.status in ("administrator", "creator")


async def check_force_join(bot, user_id):
    checks = []
    if FORCE_JOIN_PUBLIC:
        checks.append((FORCE_JOIN_PUBLIC, "public"))
    if FORCE_JOIN_PRIVATE_ID:
        try:
            checks.append((int(FORCE_JOIN_PRIVATE_ID), "private"))
        except ValueError:
            log.error("FORCE_JOIN_PRIVATE_ID must be numeric, normally -100...")
            return False
    for chat_ref, _ in checks:
        try:
            member = await bot.get_chat_member(chat_ref, user_id)
            if member.status in ("left", "kicked"):
                return False
        except TelegramError as exc:
            log.warning("Force-join check failed for %s: %s", chat_ref, exc)
            return False
    return True


def join_keyboard():
    rows = []
    if FORCE_JOIN_PUBLIC:
        public_link = "https://t.me/" + FORCE_JOIN_PUBLIC.lstrip("@").replace("https://t.me/", "")
        rows.append([InlineKeyboardButton("➕ Join Public Channel", url=public_link)])
    if FORCE_JOIN_PRIVATE_LINK:
        rows.append([InlineKeyboardButton("🔒 Join Private Channel", url=FORCE_JOIN_PRIVATE_LINK)])
    rows.append([InlineKeyboardButton("🔄 I Joined - Verify", callback_data="verify_join")])
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    register_user(u)
    if u.id != OWNER_ID and not await check_force_join(context.bot, u.id):
        await update.effective_message.reply_text(
            "🔐 <b>Bot use karne se pehle dono channels join karein.</b>\n\n"
            "Join karne ke baad <b>I Joined - Verify</b> dabayein.",
            parse_mode="HTML", reply_markup=join_keyboard())
        return
    msg = (f"🚀 <b>{stylish('TITAN CHANNEL MANAGER')}</b>\n\n"
           + quote_html("⚡ Smart controls. Clean management. Full command at your fingertips.")
           + "\n\nWelcome! Neeche diye gaye dashboard se apne connected channels manage karein.\n"
           "<i>Tip: Bot ko channel admin banayein aur required permissions dein.</i>\n\n"
           f"👨‍💻 Developer: {html.escape(DEVELOPER)}")
    await update.effective_message.reply_text(msg, parse_mode="HTML", reply_markup=main_keyboard(u.id))


async def show_menu(q, context, page="home"):
    uid = q.from_user.id
    cid = get_active_channel(uid)
    back = [[InlineKeyboardButton("⬅️ Back to dashboard", callback_data="m:home")]]
    if page == "home":
        await q.edit_message_text(f"🚀 <b>{stylish('TITAN CHANNEL MANAGER')}</b>\n{quote_html('Choose a control panel below.')}", parse_mode="HTML", reply_markup=main_keyboard(uid)); return
    if page == "broadcast":
        if uid != OWNER_ID:
            await q.edit_message_text("⛔ Owner only."); return
        context.user_data["pending_input"] = "broadcast"
        await q.edit_message_text("📣 <b>BROADCAST CENTER</b>\n\nSend the text you want to publish to every connected channel. For photos/videos, use /broadcast as a reply to that media message.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(back)); return
    if page == "premium":
        if uid != OWNER_ID:
            await q.edit_message_text("⛔ Premium access sirf bot owner manage kar sakta hai."); return
        user_rows = list(users.find({"user_id": {"$ne": OWNER_ID}}).sort("joined_at", -1).limit(40))
        kb = []
        for u in user_rows:
            label = ("⭐ " if u.get("is_premium") else "👤 ") + (("@" + u["username"]) if u.get("username") else (u.get("first_name") or str(u["user_id"])))
            action = "revoke" if u.get("is_premium") else "grant"
            kb.append([InlineKeyboardButton(label[:55], callback_data=f"p:{action}:{u['user_id']}", style="danger" if action == "revoke" else "success")])
        kb += back
        info = "Green = grant premium, red = revoke." if user_rows else "Abhi koi user registered nahi hai. Pehle user ko bot par /start karne ko kahein."
        await q.edit_message_text("⭐ <b>GIVE PREMIUM</b>\n" + info, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "connect":
        context.user_data["pending_input"] = "connect"
        await q.edit_message_text("🔗 <b>CONNECT CHANNEL</b>\n\nSend any one of these:\n• Public channel: <code>@username</code> or t.me link\n• Private channel: numeric <code>-100...</code> ID (bot must already be admin)\n• Or forward an original channel post with source visible.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(back)); return
    if page == "channels":
        rows = list_channels(uid)
        kb = [[InlineKeyboardButton("📢 " + (r.get("title") or str(r["chat_id"]))[:38], callback_data=f"select:{r['chat_id']}")] for r in rows]
        kb.append([InlineKeyboardButton("➕ Connect channel", callback_data="m:connect"), InlineKeyboardButton("⬅️ Back", callback_data="m:home")])
        await q.edit_message_text("📡 <b>CONNECTED CHANNELS</b>\nSelect a channel to make it active:", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "filters":
        kinds = sorted(MEDIA_TYPES | {"forward", "poll", "link"})
        kb = []
        for k in kinds:
            key = "media_" + k if k in MEDIA_TYPES else "filter_" + k
            default = "on" if k in MEDIA_TYPES else "off"
            state = setting(cid or 0, key, default)
            kb.append([InlineKeyboardButton(("🟢 " if state == "on" else "🔴 ") + stylish(k.title()), callback_data=f"f:{k}")])
        kb += back
        await q.edit_message_text("🎛 <b>FILTER CONTROL</b>\nTap a filter to toggle it. Media ON = allow; media OFF = block. Link/forward/poll ON = block.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "delete":
        kb = [[InlineKeyboardButton(x, callback_data=f"d:{x}") for x in ("30m", "6h", "24h")], [InlineKeyboardButton("🔴 OFF", callback_data="d:off")], [InlineKeyboardButton("FOMO 5m", callback_data="fm:5"), InlineKeyboardButton("FOMO 10m", callback_data="fm:10"), InlineKeyboardButton("FOMO 30m", callback_data="fm:30")], [InlineKeyboardButton("FOMO OFF", callback_data="fm:off")]] + back
        await q.edit_message_text("🧹 <b>AUTO DELETE & FOMO</b>\nChoose a timer for new channel posts.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "night":
        kb = [[InlineKeyboardButton("🟣 22:00–07:00", callback_data="n:22:00:07:00"), InlineKeyboardButton("🔵 23:00–06:00", callback_data="n:23:00:06:00")], [InlineKeyboardButton("🔴 OFF", callback_data="n:off")]] + back
        await q.edit_message_text("🌙 <b>NIGHT MODE</b>\nChoose a schedule (Asia/Kolkata). Custom time: /night 22:00 07:00", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "buttons":
        kb = [[InlineKeyboardButton("🟢 Set Auto Button", callback_data="b:auto")], [InlineKeyboardButton("🔵 Next Post Button", callback_data="b:once")], [InlineKeyboardButton("❌ Remove Auto Button", callback_data="b:off")]] + back
        await q.edit_message_text("🔘 <b>POST BUTTONS</b>\nTap an option, then send <code>Label | https://example.com</code>.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "moderation":
        kb = [[InlineKeyboardButton("SmartFilter ON/OFF", callback_data="t:smartfilter"), InlineKeyboardButton("LinkScan ON/OFF", callback_data="t:linkscan")], [InlineKeyboardButton("Emergency Lock", callback_data="t:timer")]] + back
        await q.edit_message_text("🛡 <b>MODERATION TOOLS</b>\nUse /timer 30 to enable emergency lock, /timer off to disable.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "words":
        kb = [[InlineKeyboardButton("🟢 Add word", callback_data="w:add"), InlineKeyboardButton("🔵 List words", callback_data="w:list")], [InlineKeyboardButton("🔴 Remove word", callback_data="w:remove")]] + back
        await q.edit_message_text("📝 <b>BLOCKED WORDS</b>\nManage the words blocked in the active channel using buttons or /addword and /removeword.", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb)); return
    if page == "panel":
        if not cid or not channel_exists(cid):
            await q.edit_message_text("Pehle channel connect/select karein.", reply_markup=main_keyboard(update.effective_user.id)); return
        row = channels.find_one({"chat_id": cid}) or {}
        blocked_media = [k for k in MEDIA_TYPES if setting(cid, "media_"+k, "on") == "off"]
        blocked = [k for k in ("link", "forward", "poll") if setting(cid, "filter_"+k, "off") == "on"]
        txt = (f"⚙️ <b>{html.escape(row.get('title', str(cid)))}</b>\nID: <code>{cid}</code>\n\n"
               f"Blocked media: {', '.join(sorted(blocked_media)) or 'None'}\nBlocked content: {', '.join(blocked) or 'None'}\n"
               f"Night: {setting(cid,'night_start','off')} – {setting(cid,'night_end','off')}\n"
               f"Auto-delete: {setting(cid,'autodelete','off') or 'OFF'}\nFOMO: {setting(cid,'fomo_minutes','off') or 'OFF'} min")
        await q.edit_message_text(txt, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(back)); return
    if page == "help":
        await q.edit_message_text("📚 Commands: /connect, /channels, /panel, /filter, /addword, /removeword, /words, /night, /timer, /autodelete, /fomo, /autobtn, /addbtn, /broadcast, /stats.\n\nUse /connect @username, /connect -1001234567890, or forward a channel post.", reply_markup=InlineKeyboardMarkup(back)); return


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q: return
    data = q.data or ""
    if data == "verify_join":
        await q.answer(); register_user(q.from_user)
        if q.from_user.id == OWNER_ID or await check_force_join(context.bot, q.from_user.id):
            await q.edit_message_text("✅ Verification successful! Ab /start bhejein.")
        else:
            await q.edit_message_text("❌ Abhi membership confirm nahi hui. Dono join karke Verify dabayein.", reply_markup=join_keyboard())
        return
    await q.answer()
    if data.startswith("select:"):
        try:
            cid = int(data.split(":", 1)[1])
            if user_owns_channel(q.from_user.id, cid):
                set_active_channel(q.from_user.id, cid)
                await q.edit_message_text(f"✅ Active channel selected: <code>{cid}</code>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⚙️ Open Dashboard", callback_data="m:panel")], [InlineKeyboardButton("⬅️ Home", callback_data="m:home")]]))
        except (ValueError, TelegramError): pass
        return
    if data.startswith("p:"):
        if q.from_user.id != OWNER_ID:
            await q.answer("Owner only", show_alert=True); return
        _, action, raw_uid = data.split(":", 2)
        target_uid = int(raw_uid)
        users.update_one({"user_id": target_uid}, {"$set": {"is_premium": action == "grant"}}, upsert=True)
        try:
            await context.bot.send_message(target_uid, "⭐ Aapko TITAN CHANNEL MANAGER Premium access grant kiya gaya hai." if action == "grant" else "Premium status revoke kar diya gaya hai.")
        except TelegramError:
            pass
        await show_menu(q, context, "premium"); return
    if data.startswith("m:"):
        await show_menu(q, context, data.split(":", 1)[1]); return
    cid = get_active_channel(q.from_user.id)
    if not cid or not user_owns_channel(q.from_user.id, cid):
        await q.edit_message_text("Pehle apna channel connect/select karein.", reply_markup=main_keyboard(update.effective_user.id)); return
    if data.startswith("f:"):
        kind = data.split(":", 1)[1]
        key = "media_"+kind if kind in MEDIA_TYPES else "filter_"+kind
        default = "on" if kind in MEDIA_TYPES else "off"
        set_setting(cid, key, "off" if setting(cid, key, default) == "on" else "on")
        await show_menu(q, context, "filters"); return
    if data.startswith("d:"):
        value = data.split(":", 1)[1]; set_setting(cid, "autodelete", DELETE_OPTIONS.get(value, ""))
        await show_menu(q, context, "delete"); return
    if data.startswith("fm:"):
        value = data.split(":", 1)[1]; set_setting(cid, "fomo_minutes", "" if value == "off" else value)
        await show_menu(q, context, "delete"); return
    if data.startswith("n:"):
        value = data.split(":", 1)[1]
        if value == "off": set_setting(cid, "night_start", ""); set_setting(cid, "night_end", "")
        else:
            sh, sm, eh, em = value.split(":")
            set_setting(cid, "night_start", f"{sh}:{sm}"); set_setting(cid, "night_end", f"{eh}:{em}")
        await show_menu(q, context, "night"); return
    if data.startswith("b:"):
        action = data.split(":", 1)[1]
        if action == "off": set_setting(cid, "autobtn", ""); await q.edit_message_text("✅ Auto button removed.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Dashboard", callback_data="m:home")]])); return
        context.user_data["pending_input"] = "autobtn" if action == "auto" else "addbtn"
        await q.edit_message_text("Send button as: <code>Label | https://example.com</code>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="m:buttons")]])); return
    if data.startswith("t:"):
        key = data.split(":", 1)[1]
        if key == "timer":
            context.user_data["pending_input"] = "timer"
            await q.edit_message_text("Send lock duration in minutes (1–10080), or 0 to turn off."); return
        set_setting(cid, key, "off" if setting(cid, key, "off") == "on" else "on")
        await show_menu(q, context, "moderation"); return
    if data.startswith("w:"):
        action = data.split(":", 1)[1]
        if action == "list":
            items = get_words(cid); await q.edit_message_text("Blocked words:\n" + ("\n".join("• "+x for x in items) if items else "None"), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="m:words")]])); return
        context.user_data["pending_input"] = "addword" if action == "add" else "removeword"
        await q.edit_message_text("Send the word to " + ("block:" if action == "add" else "remove:")); return


async def private_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return
    pending = context.user_data.pop("pending_input", None)
    if not pending:
        return
    msg = update.effective_message
    raw = (msg.text or "").strip()
    if pending == "broadcast":
        if user.id != OWNER_ID:
            await msg.reply_text("⛔ Broadcast sirf bot owner kar sakta hai.")
            return
        if not raw:
            await msg.reply_text("Broadcast text khaali nahi ho sakta. Dobara send karein.")
            context.user_data["pending_input"] = "broadcast"
            return
        targets = list_channels()
        if not targets:
            await msg.reply_text("Abhi koi channel connected nahi hai.", reply_markup=main_keyboard(user.id)); return
        status = await msg.reply_text(f"📣 Broadcasting to {len(targets)} connected channels...")
        sent = failed = 0
        for target in targets:
            try:
                await context.bot.send_message(chat_id=target["chat_id"], text=raw[:4096], disable_web_page_preview=True)
                sent += 1
            except TelegramError as exc:
                failed += 1
                log.warning("Broadcast failed for %s: %s", target["chat_id"], exc)
        await status.edit_text(f"✅ Broadcast finished\nSent: {sent}\nFailed: {failed}\nTotal: {len(targets)}")
        return
    if pending == "connect":
        if not raw:
            await msg.reply_text("Send @username, public t.me link, or private -100... channel ID.")
            return
        value = raw.replace("https://t.me/", "").replace("http://t.me/", "").strip("/").split("/")[0]
        target = int(value) if re.fullmatch(r"-?\d+", value) else (value if value.startswith("@") else "@" + value)
        try:
            chat = await context.bot.get_chat(target)
            if chat.type != ChatType.CHANNEL or not await ensure_bot_admin(context.bot, chat.id):
                await msg.reply_text("Bot ko channel mein admin banayein; phir dobara try karein.")
                return
            existing = channels.find_one({"chat_id": chat.id})
            if existing and existing.get("connected_by") != user.id and user.id != OWNER_ID:
                await msg.reply_text("⛔ Ye channel pehle kisi doosre user ke account se connect hai.")
                return
            add_channel(chat, user.id)
            set_active_channel(user.id, chat.id)
            await msg.reply_text(f"✅ Connected: <b>{html.escape(chat.title or str(chat.id))}</b>\nID: <code>{chat.id}</code>", parse_mode="HTML", reply_markup=main_keyboard(update.effective_user.id))
        except (TelegramError, ValueError) as exc:
            await msg.reply_text("Connect failed: " + html.escape(str(exc)))
    elif pending in ("autobtn", "addbtn"):
        parts = [x.strip() for x in raw.split("|", 1)]
        if len(parts) != 2 or not parts[0] or not valid_url(parts[1]):
            await msg.reply_text("Format: Label | https://example.com")
            return
        cid = get_active_channel(user.id)
        if not cid or not channel_exists(cid):
            await msg.reply_text("Pehle /channels se active channel select karein.")
            return
        set_setting(cid, "autobtn" if pending == "autobtn" else "next_button", raw)
        await msg.reply_text("✅ Auto button saved." if pending == "autobtn" else "✅ Next-post button queued.", reply_markup=main_keyboard(update.effective_user.id))
    elif pending in ("addword", "removeword"):
        cid = get_active_channel(user.id)
        if not cid or not channel_exists(cid):
            await msg.reply_text("Pehle /channels se active channel select karein.")
            return
        if not raw or len(raw) > 80:
            await msg.reply_text("Word 1–80 characters ka hona chahiye.")
            return
        if pending == "addword":
            words.update_one({"chat_id": cid, "word": raw}, {"$setOnInsert": {"chat_id": cid, "word": raw}}, upsert=True)
            await msg.reply_text("✅ Blocked word added.")
        else:
            result = words.delete_one({"chat_id": cid, "word": raw})
            await msg.reply_text("✅ Word removed." if result.deleted_count else "Word not found.")
    elif pending == "timer":
        cid = get_active_channel(user.id)
        if not cid or not channel_exists(cid):
            await msg.reply_text("Pehle /channels se active channel select karein.")
            return
        if raw.lower() in ("0", "off"):
            set_setting(cid, "lock_until", "")
            await msg.reply_text("✅ Emergency moderation disabled.")
        else:
            try:
                mins = int(raw)
                if not 1 <= mins <= 10080: raise ValueError
                set_setting(cid, "lock_until", int(time.time()) + mins * 60)
                await msg.reply_text(f"🚨 Emergency moderation enabled for {mins} minutes.")
            except ValueError:
                await msg.reply_text("Enter minutes between 1 and 10080, or 0 to turn off.")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = ("<b>CHANNELS</b>\n/connect @username\n/channels\n/panel\n\n"
           "<b>FILTERS</b>\n/filter photo off = photo block + caption repost\n"
           "/filter video off | animation off | sticker off | audio off | voice off | document off\n"
           "Media ON = allow; media OFF = block. For link/forward/poll, ON = block.\n"
           "/filter link on|off\n/filter forward on|off\n/filter poll on|off\n"
           "/addword word | /removeword word | /words\n/smartfilter on|off | /linkscan on|off\n\n"
           "<b>MODERATION</b>\n/night 22:00 07:00 | /night off\n/timer 30 | /timer off\n"
           "/autodelete 30m|6h|24h|off | /fomo 10|off\n"
           "/autobtn Label | https://example.com\n/addbtn Label | https://example.com\n\n"
           "<b>OWNER</b>\n/broadcast text (or reply to a message with /broadcast)\n/stats\n"
           f"\nDeveloper: {DEVELOPER}")
    await update.effective_message.reply_text(txt, parse_mode="HTML")


async def connect(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.effective_message.reply_text("Usage: /connect @publicusername OR /connect -1001234567890 (private ID)")
        return
    raw = context.args[0].strip()
    raw = raw.replace("https://t.me/", "").replace("http://t.me/", "").strip("/").split("/")[0]
    target = int(raw) if re.fullmatch(r"-?\d+", raw) else (raw if raw.startswith("@") else "@" + raw)
    try:
        chat = await context.bot.get_chat(target)
        if chat.type != ChatType.CHANNEL or not await ensure_bot_admin(context.bot, chat.id):
            await update.effective_message.reply_text("Bot ko broadcast channel mein admin banayein (Delete Messages + Post Messages).")
            return
        existing = channels.find_one({"chat_id": chat.id})
        if existing and existing.get("connected_by") != update.effective_user.id and update.effective_user.id != OWNER_ID:
            await update.effective_message.reply_text("⛔ Ye channel pehle kisi doosre user ke account se connect hai.")
            return
        is_new = add_channel(chat, update.effective_user.id)
        set_active_channel(update.effective_user.id, chat.id)
        await update.effective_message.reply_text(f"✅ Connected: {html.escape(chat.title or raw)}\nID: <code>{chat.id}</code>", parse_mode="HTML")
        if is_new:
            await context.bot.send_message(OWNER_ID, f"🆕 New channel connected\n{html.escape(chat.title or '')}\n<code>{chat.id}</code>", parse_mode="HTML")
    except TelegramError as e:
        await update.effective_message.reply_text("Connect failed: " + html.escape(str(e)))


async def forwarded_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    origin = getattr(msg, "forward_origin", None)
    source = getattr(origin, "chat", None) if origin else None
    if not source or source.type != ChatType.CHANNEL:
        await msg.reply_text("Channel ka original post forward karein (source visible hona chahiye).")
        return
    try:
        chat = await context.bot.get_chat(source.id)
        if not await ensure_bot_admin(context.bot, chat.id):
            await msg.reply_text("Pehle bot ko us channel ka admin banayein.")
            return
        existing = channels.find_one({"chat_id": chat.id})
        if existing and existing.get("connected_by") != update.effective_user.id and update.effective_user.id != OWNER_ID:
            await msg.reply_text("⛔ Ye channel pehle kisi doosre user ke account se connect hai.")
            return
        is_new = add_channel(chat, update.effective_user.id)
        set_active_channel(update.effective_user.id, chat.id)
        await msg.reply_text(f"✅ Connected: {html.escape(chat.title or 'Channel')}\nID: <code>{chat.id}</code>", parse_mode="HTML")
        if is_new:
            await context.bot.send_message(OWNER_ID, f"🆕 New channel connected: {html.escape(chat.title or '')}\n<code>{chat.id}</code>", parse_mode="HTML")
    except TelegramError as e:
        await msg.reply_text("Connect failed: " + html.escape(str(e)))


async def channels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = list_channels(update.effective_user.id)
    if not rows:
        await update.effective_message.reply_text("Aapka koi channel connected nahi hai. /connect se connect karein.")
        return
    kb = [[InlineKeyboardButton("📢 " + (r.get("title") or str(r["chat_id"]))[:50], callback_data=f"select:{r['chat_id']}")] for r in rows]
    await update.effective_message.reply_text("Select active channel:", reply_markup=InlineKeyboardMarkup(kb))


async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid:
        return
    row = channels.find_one({"chat_id": cid}) or {}
    active = [k for k in MEDIA_TYPES if setting(cid, "media_" + k, "on") == "off"]
    blocked = [k for k in ("link", "forward", "poll") if setting(cid, "filter_" + k, "off") == "on"]
    await update.effective_message.reply_text(
        f"⚙️ <b>{html.escape(row.get('title', str(cid)))}</b>\nID: <code>{cid}</code>\n"
        f"Blocked media: {', '.join(sorted(active)) or 'None'}\nBlocked content: {', '.join(blocked) or 'None'}\n"
        f"Night: {setting(cid,'night_start','off')} - {setting(cid,'night_end','off')}\n"
        f"Auto-delete: {setting(cid,'autodelete','off')}\nFOMO: {setting(cid,'fomo_minutes','off')} min",
        parse_mode="HTML")


async def filter_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid:
        return
    if len(context.args) != 2:
        await update.effective_message.reply_text("/filter photo off (media OFF = block) | /filter link on (link ON = block)")
        return
    kind, state = context.args[0].lower(), context.args[1].lower()
    if state not in ("on", "off") or kind not in MEDIA_TYPES | {"link", "forward", "poll"}:
        await update.effective_message.reply_text("Invalid filter. /help dekhein.")
        return
    key = "media_" + kind if kind in MEDIA_TYPES else "filter_" + kind
    set_setting(cid, key, state)
    await update.effective_message.reply_text(f"✅ {kind}: {state}")


async def addword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    word = update.effective_message.text.partition(" ")[2].strip()
    if not word or len(word) > 80:
        await update.effective_message.reply_text("Usage: /addword word"); return
    words.update_one({"chat_id": cid, "word": word}, {"$setOnInsert": {"chat_id": cid, "word": word}}, upsert=True)
    await update.effective_message.reply_text("✅ Word added.")


async def removeword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    word = update.effective_message.text.partition(" ")[2].strip()
    result = words.delete_one({"chat_id": cid, "word": word})
    await update.effective_message.reply_text("✅ Removed." if result.deleted_count else "Word not found.")


async def words_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    items = get_words(cid)
    await update.effective_message.reply_text("Blocked words:\n" + ("\n".join("• " + x for x in items) if items else "None"))


async def toggle_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    command = update.effective_message.text.split()[0].split("@")[0].lstrip("/")
    val = context.args[0].lower() if context.args else ""
    if val not in ("on", "off"):
        await update.effective_message.reply_text(f"Usage: /{command} on|off"); return
    set_setting(cid, command, val)
    await update.effective_message.reply_text(f"✅ {command}: {val}")


def valid_url(value):
    try:
        p = urlparse(value.strip())
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


async def autobtn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    raw = update.effective_message.text.partition(" ")[2].strip()
    if raw.lower() == "off":
        set_setting(cid, "autobtn", ""); await update.effective_message.reply_text("Auto button disabled."); return
    p = [x.strip() for x in raw.split("|", 1)]
    if len(p) != 2 or not p[0] or not valid_url(p[1]):
        await update.effective_message.reply_text("/autobtn Label | https://example.com"); return
    set_setting(cid, "autobtn", raw); await update.effective_message.reply_text("✅ Saved.")


async def addbtn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    raw = update.effective_message.text.partition(" ")[2].strip()
    p = [x.strip() for x in raw.split("|", 1)]
    if len(p) != 2 or not p[0] or not valid_url(p[1]):
        await update.effective_message.reply_text("/addbtn Label | https://example.com"); return
    set_setting(cid, "next_button", raw); await update.effective_message.reply_text("✅ Next-post button queued.")


async def autodelete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    v = context.args[0].lower() if context.args else ""
    if v == "off": set_setting(cid, "autodelete", "")
    elif v in DELETE_OPTIONS: set_setting(cid, "autodelete", DELETE_OPTIONS[v])
    else:
        await update.effective_message.reply_text("/autodelete 30m|6h|24h|off"); return
    await update.effective_message.reply_text("✅ Auto-delete updated.")


async def fomo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    v = context.args[0].lower() if context.args else ""
    if v == "off": set_setting(cid, "fomo_minutes", "")
    else:
        try:
            mins = int(v)
            if not 1 <= mins <= 1440: raise ValueError
            set_setting(cid, "fomo_minutes", mins)
        except ValueError:
            await update.effective_message.reply_text("/fomo 10|off (1-1440)"); return
    await update.effective_message.reply_text("✅ FOMO updated.")


def parse_clock(v):
    if not re.fullmatch(r"\d{2}:\d{2}", v): raise ValueError
    h, m = map(int, v.split(":"))
    if h > 23 or m > 59: raise ValueError
    return v


async def night(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    if context.args and context.args[0].lower() == "off":
        set_setting(cid, "night_start", ""); set_setting(cid, "night_end", "")
        await update.effective_message.reply_text("🌙 Night mode disabled."); return
    if len(context.args) != 2:
        await update.effective_message.reply_text("/night 22:00 07:00 or /night off"); return
    try:
        s, e = parse_clock(context.args[0]), parse_clock(context.args[1])
        set_setting(cid, "night_start", s); set_setting(cid, "night_end", e)
        set_setting(cid, "night_notice_day", "")
        await update.effective_message.reply_text(f"🌙 Night mode scheduled {s} to {e} ({TIMEZONE_NAME}).")
    except ValueError:
        await update.effective_message.reply_text("Time format HH:MM use karein.")


async def timer_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = await get_target(update, context)
    if not cid: return
    if context.args and context.args[0].lower() == "off":
        set_setting(cid, "lock_until", ""); await update.effective_message.reply_text("Emergency moderation off."); return
    try:
        mins = int(context.args[0])
        if not 1 <= mins <= 10080: raise ValueError
        set_setting(cid, "lock_until", int(time.time()) + mins * 60)
        await update.effective_message.reply_text(f"🚨 Emergency moderation for {mins} minutes.")
    except (ValueError, IndexError):
        await update.effective_message.reply_text("/timer 30 or /timer off")


def is_link(msg, text, entities):
    return bool(re.search(r"(https?://|www\.|t\.me/|telegram\.me/)", text, re.I) or any(e.type in ("url", "text_link") for e in entities))


def get_media_kind(msg):
    for kind in ("photo", "video", "animation", "sticker", "audio", "voice", "document"):
        if getattr(msg, kind, None): return kind
    return None


def night_active(cid):
    s, e = setting(cid, "night_start"), setting(cid, "night_end")
    if not s or not e: return False
    try: tz = ZoneInfo(TIMEZONE_NAME)
    except ZoneInfoNotFoundError: tz = timezone.utc
    now = datetime.now(tz); cur = now.hour * 60 + now.minute
    sh, sm = map(int, s.split(":")); eh, em = map(int, e.split(":"))
    a, b = sh * 60 + sm, eh * 60 + em
    return a <= cur < b if a < b else cur >= a or cur < b


async def remove_post(msg, reason, context, caption_repost=False):
    caption = msg.caption or msg.text or ""
    try:
        await msg.delete()
        inc_counter("deleted_messages")
    except TelegramError as e:
        log.warning("Delete failed (%s): %s", reason, e)
        return
    if caption_repost and caption.strip():
        try:
            await context.bot.send_message(msg.chat_id, caption[:4096], disable_web_page_preview=True)
        except TelegramError as e:
            log.warning("Caption repost failed: %s", e)


async def night_notice(msg, context):
    try:
        tz = ZoneInfo(TIMEZONE_NAME)
    except ZoneInfoNotFoundError:
        tz = timezone.utc
    day_key = datetime.now(tz).strftime("%Y-%m-%d")
    if setting(msg.chat_id, "night_notice_day", "") == day_key:
        return
    original_caption = (msg.caption or msg.text or "").strip()
    notice = "🌙 <b>NIGHT MODE ACTIVE</b>\nNew channel posts are being moderated."
    if original_caption:
        notice += "\n\n<b>Removed post caption:</b>\n" + html.escape(original_caption[:700])
    try:
        await context.bot.send_photo(msg.chat_id, photo=NIGHT_IMAGE_URL, caption=notice, parse_mode="HTML")
        set_setting(msg.chat_id, "night_notice_day", day_key)
    except TelegramError as e:
        log.warning("Night image send failed: %s", e)
        try:
            await context.bot.send_message(msg.chat_id, notice, parse_mode="HTML")
            set_setting(msg.chat_id, "night_notice_day", day_key)
        except TelegramError:
            pass


async def handle_channel_post(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.channel_post
    if not msg or not channel_exists(msg.chat_id): return
    cid = msg.chat_id
    lock_until = setting(cid, "lock_until", "")
    if lock_until:
        try:
            if int(lock_until) > int(time.time()):
                await remove_post(msg, "timer", context)
                return
            set_setting(cid, "lock_until", "")
        except ValueError: set_setting(cid, "lock_until", "")
    if night_active(cid):
        # Delete the post and publish the supplied night image once per local date, with its caption.
        await remove_post(msg, "night", context)
        await night_notice(msg, context)
        return

    kind = get_media_kind(msg)
    # Media setting: ON = allowed, OFF = delete. For photos, preserve/repost caption only.
    if kind and setting(cid, "media_" + kind, "on") == "off":
        await remove_post(msg, "media_filter", context, caption_repost=True)
        return
    if msg.forward_origin and setting(cid, "filter_forward", "off") == "on":
        await remove_post(msg, "forward_filter", context); return
    if msg.poll and setting(cid, "filter_poll", "off") == "on":
        await remove_post(msg, "poll_filter", context); return

    text = msg.text or msg.caption or ""
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    if setting(cid, "filter_link", "off") == "on" and is_link(msg, text, entities):
        await remove_post(msg, "link_filter", context); return
    if setting(cid, "linkscan", "off") == "on" and is_link(msg, text, entities):
        await remove_post(msg, "linkscan", context); return
    raw = unicodedata.normalize("NFKC", text).casefold()
    norm = "".join(c for c in raw if c.isalnum())
    for w in get_words(cid):
        w0 = unicodedata.normalize("NFKC", w).casefold()
        if w0 in raw or (setting(cid, "smartfilter", "off") == "on" and "".join(c for c in w0 if c.isalnum()) in norm):
            await remove_post(msg, "blocked_word", context); return

    button_specs = [x for x in (setting(cid, "autobtn", ""), setting(cid, "next_button", "")) if x]
    if button_specs:
        row = []
        for spec in button_specs:
            p = [x.strip() for x in spec.split("|", 1)]
            if len(p) == 2 and valid_url(p[1]): row.append(InlineKeyboardButton(p[0][:64], url=p[1]))
        if row:
            try: await msg.edit_reply_markup(reply_markup=InlineKeyboardMarkup([row]))
            except TelegramError as e: log.info("Button attach failed: %s", e)
        if setting(cid, "next_button", ""):
            set_setting(cid, "next_button", "")

    delay = 0
    try:
        if setting(cid, "autodelete", ""): delay = int(setting(cid, "autodelete"))
        if setting(cid, "fomo_minutes", ""):
            f = int(setting(cid, "fomo_minutes")) * 60
            delay = min(delay, f) if delay else f
    except ValueError: delay = 0
    if delay:
        scheduled.update_one({"chat_id": cid, "message_id": msg.message_id},
            {"$set": {"chat_id": cid, "message_id": msg.message_id, "delete_at": int(time.time()) + delay}}, upsert=True)


async def delete_worker(app):
    while True:
        try:
            now = int(time.time())
            due = list(scheduled.find({"delete_at": {"$lte": now}}).limit(100))
            for item in due:
                scheduled.delete_one({"_id": item["_id"]})
                try:
                    await app.bot.delete_message(item["chat_id"], item["message_id"])
                    inc_counter("deleted_messages")
                except TelegramError as e: log.info("Scheduled delete failed: %s", e)
        except Exception: log.exception("Delete worker error")
        await asyncio.sleep(5)


@owner_only
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    total_users = users.count_documents({})
    total_channels = channels.count_documents({})
    deleted = get_count("deleted_messages")
    new_channels = get_count("new_channels")
    await update.effective_message.reply_text(
        "📊 <b>TITAN BOT STATS</b>\n\n"
        f"👥 Total users: <b>{total_users}</b>\n"
        f"📢 Connected channels: <b>{total_channels}</b>\n"
        f"🗑 Total deleted messages: <b>{deleted}</b>\n"
        f"🆕 Channels connected: <b>{new_channels}</b>\n"
        f"🕒 Updated: <code>{datetime.now().strftime('%d-%m-%Y %H:%M:%S')}</code>", parse_mode="HTML")


@owner_only
async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    targets = list_channels()
    if not targets:
        await msg.reply_text("No connected channels."); return
    text = msg.text.partition(" ")[2].strip()
    if not text and not msg.reply_to_message:
        await msg.reply_text("Usage: /broadcast Your message\nYa kisi message ko reply karke /broadcast bhejein."); return
    sent = failed = 0
    status = await msg.reply_text(f"📣 Broadcasting to {len(targets)} saved channels...")
    for target in targets:
        cid = target["chat_id"]
        try:
            if msg.reply_to_message:
                await context.bot.copy_message(chat_id=cid, from_chat_id=msg.chat_id,
                    message_id=msg.reply_to_message.message_id)
            else:
                await context.bot.send_message(chat_id=cid, text=text[:4096], disable_web_page_preview=True)
            sent += 1
        except TelegramError as e:
            failed += 1
            log.warning("Broadcast failed for %s: %s", cid, e)
    await status.edit_text(f"✅ Broadcast finished\nSent: {sent}\nFailed: {failed}\nTotal connected: {len(targets)}")


async def private_user_tracker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user and update.effective_chat and update.effective_chat.type == ChatType.PRIVATE:
        register_user(update.effective_user)
        if update.effective_user.id != OWNER_ID and not await check_force_join(context.bot, update.effective_user.id):
            await update.effective_message.reply_text("🔐 Dono force-join channels join karein, phir /start se verify karein.", reply_markup=join_keyboard())


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error("Unhandled exception: %s", context.error, exc_info=context.error)


async def post_init(app):
    app.create_task(delete_worker(app))


def main():
    try:
        import telegram
        version = tuple(int(x) for x in telegram.__version__.split(".")[:2])
        if version < (22, 7):
            raise SystemExit("Colored inline buttons require python-telegram-bot 22.7+. Run: pip install -U python-telegram-bot")
    except (ImportError, ValueError):
        raise SystemExit("Install python-telegram-bot 22.7+: pip install -U python-telegram-bot")
    if not BOT_TOKEN: raise SystemExit("BOT_TOKEN missing in .env")
    if not OWNER_ID: raise SystemExit("OWNER_ID missing in .env")
    try: init_db()
    except PyMongoError as e: raise SystemExit(f"MongoDB connection failed: {e}")
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("connect", connect))
    app.add_handler(CommandHandler("channels", channels_cmd))
    app.add_handler(CommandHandler("panel", panel))
    app.add_handler(CommandHandler("filter", filter_cmd))
    app.add_handler(CommandHandler("addword", addword))
    app.add_handler(CommandHandler("removeword", removeword))
    app.add_handler(CommandHandler("words", words_cmd))
    app.add_handler(CommandHandler("smartfilter", toggle_cmd))
    app.add_handler(CommandHandler("linkscan", toggle_cmd))
    app.add_handler(CommandHandler("autobtn", autobtn))
    app.add_handler(CommandHandler("addbtn", addbtn))
    app.add_handler(CommandHandler("autodelete", autodelete))
    app.add_handler(CommandHandler("fomo", fomo))
    app.add_handler(CommandHandler("night", night))
    app.add_handler(CommandHandler("timer", timer_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("broadcast", broadcast_cmd))
    app.add_handler(MessageHandler(filters.FORWARDED & filters.ChatType.PRIVATE, forwarded_channel))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, private_input), group=1)
    app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST, handle_channel_post))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, private_user_tracker), group=10)
    app.add_error_handler(error_handler)
    log.info("TITAN CHANNEL MANAGER (MongoDB) started")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
