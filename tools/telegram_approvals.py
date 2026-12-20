"""Telegram approvals: shared logic for the bot and for "Send to Telegram" in the UI.

Safety rules:
* Only chats listed in ``TELEGRAM_ALLOWED_CHAT_IDS`` get messages or can decide anything.
  Messages and button presses from any other chat are ignored (and logged with the chat id,
  so the owner can find their own id).
* Approving only schedules an item in the calendar; nothing is ever posted.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import config
from agents.schemas import ReelResult, TeamScript
from core import db
from core.brand import load_brand
from core.logging_setup import get_logger

log = get_logger(__name__)

CAPTION_LIMIT = 1024          # Telegram's limit for media captions
VIDEO_LIMIT_MB = 49           # bots can upload files up to 50 MB


class TelegramNotConfigured(RuntimeError):
    pass


def is_allowed(chat_id: int | None) -> bool:
    return chat_id is not None and chat_id in config.TELEGRAM_ALLOWED_CHAT_IDS


def configured() -> str | None:
    """None if Telegram is ready, else a plain-English reason."""
    if not config.TELEGRAM_BOT_TOKEN:
        return "TELEGRAM_BOT_TOKEN is not set (create a bot with @BotFather)."
    if not config.TELEGRAM_ALLOWED_CHAT_IDS:
        return ("TELEGRAM_ALLOWED_CHAT_IDS is empty. Run `python -m bot.telegram_bot`, message your bot, "
                "and copy the chat id it prints.")
    return None


# ── items ─────────────────────────────────────────────────

@dataclass
class Item:
    item_type: str          # ai_reel | team_script
    item_id: int
    concept_id: str
    title: str
    status: str
    file_path: str | None
    text: str               # message body (no secrets, plain text)


def load_item(item_type: str, item_id: int) -> Item | None:
    table = "ai_reels" if item_type == "ai_reel" else "team_scripts"
    with db.connect() as conn:
        r = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if not r:
            return None
        t = conn.execute("SELECT title FROM concepts WHERE run_id = ? AND concept_id = ?",
                         (r["run_id"], r["concept_id"])).fetchone()
    title = t["title"] if t else r["concept_id"]
    if item_type == "ai_reel":
        res = ReelResult.model_validate_json(r["storyboard"])
        lines = [f"🤖 AI reel: {title} (v{res.version}, {res.duration_s:.0f}s)",
                 f"Hook: “{res.storyboard.hook_text}”",
                 "🏷️ AI label required when posting."]
        lines += [f"⚠️ {f}" for f in res.safety_flags[:3]]
        return Item(item_type, item_id, r["concept_id"], title, r["status"], r["path"], "\n".join(lines))
    s = TeamScript.model_validate_json(r["json"])
    lines = [f"🎬 Team shoot: {title} ({s.duration_s}s)", s.one_line_pitch,
             f"Hook: {s.hook.first_2s}", f"Cast: {', '.join(m.name for m in s.cast)}",
             f"Post: {s.best_post_time}"]
    if r["fallback_reason"]:
        lines.append("↩️ Fell back from an AI reel.")
    lines += [f"⚠️ {f}" for f in s.safety_flags[:3]]
    return Item(item_type, item_id, r["concept_id"], title, r["status"], r["pdf_path"], "\n".join(lines))


def pending_items(limit: int = 10) -> list[Item]:
    """Items waiting for approval, newest first (latest version per concept for reels)."""
    with db.connect() as conn:
        reels = conn.execute("SELECT id FROM ai_reels WHERE status = 'pending_approval' ORDER BY id DESC "
                             "LIMIT ?", (limit,)).fetchall()
        scripts = conn.execute("SELECT id FROM team_scripts WHERE status = 'pending_approval' ORDER BY id DESC "
                               "LIMIT ?", (limit,)).fetchall()
    items = [load_item("ai_reel", r["id"]) for r in reels] + [load_item("team_script", r["id"]) for r in scripts]
    seen, out = set(), []
    for it in items:
        if it and (it.item_type, it.concept_id, it.title) not in seen:
            seen.add((it.item_type, it.concept_id, it.title))
            out.append(it)
    return out[:limit]


def callback_data(action: str, item: Item) -> str:
    """Button payload, e.g. 'ok|ai_reel|12' (Telegram allows 64 bytes)."""
    return f"{action}|{item.item_type}|{item.item_id}"


def handle_decision(data: str, chat_id: int | None, who: str, today: date | None = None) -> str:
    """Apply an Approve/Reject button press. Returns the text to show in Telegram."""
    from ui import data as uidata

    if not is_allowed(chat_id):
        log.warning("Telegram: ignored a button press from chat %s (not allowed)", chat_id)
        return "Not allowed."
    try:
        action, item_type, raw_id = data.split("|")
        item_id = int(raw_id)
        assert action in ("ok", "no") and item_type in ("ai_reel", "team_script")
    except (ValueError, AssertionError):
        return "That button is out of date."
    item = load_item(item_type, item_id)
    if item is None:
        return "That item no longer exists."
    if item.status != "pending_approval":
        return f"Already decided: {item.title} is {item.status.replace('_', ' ')}."
    who = f"{(who or 'Someone')[:40]} (Telegram)"
    if action == "ok":
        day = (today or date.today()) + timedelta(days=1)
        uidata.decide(item_type, item_id, "approved", who, "approved in Telegram", day)
        return f"✅ Approved: {item.title}. Scheduled for {day:%a %d %b} in the Content Calendar. Nothing is posted automatically."
    uidata.decide(item_type, item_id, "rejected", who, "rejected in Telegram")
    return f"✖️ Rejected: {item.title}."


def week_text(today: date | None = None) -> str:
    from ui import data as uidata

    today = today or date.today()
    start = today - timedelta(days=today.weekday())
    items = uidata.calendar_items(start)
    if not items:
        return f"🗓️ Nothing scheduled for the week of {start:%d %b}."
    lines = [f"🗓️ Week of {start:%d %b}"]
    for it in items:
        lines.append(f"{it.day:%a %d} · {'🤖' if it.kind == 'ai' else '🎬'} {it.title} · {it.status}")
    return "\n".join(lines)


# ── sending (used by the UI and after a scan) ──────────────

def _keyboard(item: Item):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approve (post tomorrow)", callback_data=callback_data("ok", item)),
                                  InlineKeyboardButton("✖️ Reject", callback_data=callback_data("no", item))]])


async def _send_item(bot, chat_id: int, item: Item) -> None:
    caption = (item.text + "\n\n" + load_brand().disclaimer)[:CAPTION_LIMIT]
    path = Path(item.file_path) if item.file_path else None
    markup = _keyboard(item)
    if path and path.exists() and item.item_type == "ai_reel" and path.stat().st_size < VIDEO_LIMIT_MB * 1024 * 1024:
        with path.open("rb") as f:
            await bot.send_video(chat_id=chat_id, video=f, caption=caption, reply_markup=markup,
                                 supports_streaming=True, read_timeout=120, write_timeout=120)
    elif path and path.exists() and item.item_type == "team_script":
        with path.open("rb") as f:
            await bot.send_document(chat_id=chat_id, document=f, filename=path.name, caption=caption,
                                    reply_markup=markup, read_timeout=60, write_timeout=60)
    else:
        await bot.send_message(chat_id=chat_id, text=caption, reply_markup=markup)


def _run(coro_factory, bot_factory=None):
    """Run async Telegram calls from sync code (Streamlit, the pipeline)."""
    reason = configured()
    if reason:
        raise TelegramNotConfigured(reason)

    async def main():
        if bot_factory:
            bot = bot_factory()
            return await coro_factory(bot)
        from telegram import Bot

        async with Bot(config.TELEGRAM_BOT_TOKEN) as bot:
            return await coro_factory(bot)

    return asyncio.run(main())


def send_item(item_type: str, item_id: int, bot_factory=None) -> int:
    """Send one reel (video) or brief (PDF) with Approve/Reject buttons to every allowed chat."""
    item = load_item(item_type, item_id)
    if item is None:
        raise ValueError("That item no longer exists.")

    async def go(bot):
        for chat in sorted(config.TELEGRAM_ALLOWED_CHAT_IDS):
            await _send_item(bot, chat, item)
        return len(config.TELEGRAM_ALLOWED_CHAT_IDS)

    n = _run(go, bot_factory)
    log.info("Telegram: sent %s %s to %d chat(s)", item_type, item_id, n)
    return n


def send_text(text: str, bot_factory=None) -> int:
    async def go(bot):
        for chat in sorted(config.TELEGRAM_ALLOWED_CHAT_IDS):
            await bot.send_message(chat_id=chat, text=text[:4000])
        return len(config.TELEGRAM_ALLOWED_CHAT_IDS)

    return _run(go, bot_factory)


def run_summary_text(summary: dict) -> str:
    lines = ["📡 TrendReel scan finished",
             f"{summary.get('trends', 0)} trends → {summary.get('concepts', 0)} concepts",
             f"🤖 {summary.get('ai_reels_ready', 0)} AI reel(s) and 🎬 {summary.get('team_scripts', 0)} team brief(s) "
             "waiting for approval.", "Send /pending to review them here."]
    if summary.get("errors"):
        lines.append(f"⚠️ {len(summary['errors'])} problem(s); see the app.")
    return "\n".join(lines)
