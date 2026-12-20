"""TrendReel Telegram approval bot.

Run:  python -m bot.telegram_bot

Commands (allowed chats only): /pending · /calendar · /help
Each pending item comes with ✅ Approve / ✖️ Reject buttons. Approving schedules
it for tomorrow in the Content Calendar; nothing is ever posted.

Chats not in TELEGRAM_ALLOWED_CHAT_IDS get no reply at all. Their chat id is
printed in this terminal, so you can message your bot once to find your own id.
"""
from __future__ import annotations

import sys

import config
from core import db
from core.logging_setup import get_logger
from tools import telegram_approvals as tg

log = get_logger("telegram_bot")

HELP = ("TrendReel approvals bot (concept demo, not affiliated with the brand).\n"
        "/pending: items waiting for approval, with Approve / Reject buttons\n"
        "/calendar: this week's approved items\n"
        "Approving only schedules an item. Nothing is posted automatically.")


def build_app(token: str | None = None):
    from telegram import Update
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    allowed = filters.Chat(chat_id=sorted(config.TELEGRAM_ALLOWED_CHAT_IDS)) if config.TELEGRAM_ALLOWED_CHAT_IDS \
        else filters.Chat(chat_id=[])

    async def help_(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(HELP)

    async def pending(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        items = tg.pending_items()
        if not items:
            await update.effective_message.reply_text("Nothing is waiting for approval. 🎉")
            return
        await update.effective_message.reply_text(f"{len(items)} item(s) waiting for approval:")
        for it in items:
            await tg._send_item(context.bot, update.effective_chat.id, it)

    async def calendar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await update.effective_message.reply_text(tg.week_text())

    async def button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        chat_id = q.message.chat.id if q.message else None
        if not tg.is_allowed(chat_id):          # buttons don't go through chat filters: check here too
            log.warning("Ignored a button press from chat %s (not in TELEGRAM_ALLOWED_CHAT_IDS)", chat_id)
            await q.answer()
            return
        who = q.from_user.full_name if q.from_user else "Someone"
        result = tg.handle_decision(q.data or "", chat_id, who)
        await q.answer(result[:190])
        try:
            await q.edit_message_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001 - message too old to edit; the reply below is enough
            pass
        await q.message.reply_text(result)

    async def stranger(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        chat = update.effective_chat
        log.warning("Ignored a message from chat id %s (%s). To allow it, add it to TELEGRAM_ALLOWED_CHAT_IDS.",
                    chat.id if chat else "?", (chat.type if chat else ""))

    app = Application.builder().token(token or config.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler(["start", "help"], help_, filters=allowed))
    app.add_handler(CommandHandler("pending", pending, filters=allowed))
    app.add_handler(CommandHandler("calendar", calendar, filters=allowed))
    app.add_handler(CallbackQueryHandler(button))
    app.add_handler(MessageHandler(~allowed, stranger), group=1)
    return app


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    if not config.TELEGRAM_BOT_TOKEN:
        print("❌ TELEGRAM_BOT_TOKEN is not set. Create a bot with @BotFather in Telegram and add the token to .env.")
        return 1
    if not config.TELEGRAM_ALLOWED_CHAT_IDS:
        print("⚠️  TELEGRAM_ALLOWED_CHAT_IDS is empty: the bot will answer nobody.\n"
              "   Send your bot any message now; your chat id will be printed below. Add it to .env and restart.")
    else:
        print(f"🤖 TrendReel bot running for {len(config.TELEGRAM_ALLOWED_CHAT_IDS)} allowed chat(s). Ctrl+C to stop.")
    build_app().run_polling(drop_pending_updates=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
