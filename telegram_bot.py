# -*- coding: utf-8 -*-
"""
Telegram Bot — Guild Glory Bot control panel.
Admin-only for launching squads. Users can see live status.
"""
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)
from config import TELEGRAM_BOT_TOKEN, ADMIN_ID
from bot_state import bot_state
import br_engine
from storage import load_all_team_files, load_glory, delete_team_file


user_state = {}


def _is_admin(uid):
    return int(uid) == int(ADMIN_ID)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    is_admin = _is_admin(uid)
    text = (
        f"🎮 <b>TANBIR YT — Guild Glory Bot</b>\n\n"
        f"Your ID: <code>{uid}</code>\n"
        f"Role: {'👑 Admin' if is_admin else '👤 User'}\n\n"
        f"Use the buttons below:"
    )
    kb = [
        [InlineKeyboardButton("⚔️ Guild Glory Bot", callback_data="guild_glory")],
        [InlineKeyboardButton("📊 Live Dashboard", callback_data="live_dash")],
        [InlineKeyboardButton("🏰 Active Teams", callback_data="active_teams")],
    ]
    if is_admin:
        kb.append([InlineKeyboardButton("🛑 Pause All", callback_data="pause_all")])
        kb.append([InlineKeyboardButton("▶️ Resume All", callback_data="resume_all")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data
    uid = q.from_user.id

    if data == "guild_glory":
        user_state[uid] = {"stage": "wait_region"}
        regions = ["BD", "IND", "ID", "ME", "PK", "US", "BR", "SG"]
        kb = [[InlineKeyboardButton(r, callback_data=f"region_{r}")] for r in regions]
        kb.append([InlineKeyboardButton("⬅️ Back", callback_data="back_start")])
        await q.edit_message_text(
            "⚔️ <b>Guild Glory Bot</b>\n\nSelect region:",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML"
        )

    elif data.startswith("region_"):
        if not _is_admin(uid):
            await q.edit_message_text("❌ Only admin can launch squads.")
            return
        region = data.split("_", 1)[1]
        user_state[uid] = {"stage": "wait_clan", "region": region}
        await q.edit_message_text(
            f"✅ Region: <b>{region}</b>\n\nNow send the <b>Guild / Clan ID</b>:",
            parse_mode="HTML"
        )

    elif data == "live_dash":
        accs = list(bot_state.accounts.values())
        online = sum(1 for a in accs if not a.get("is_paused") and "ONLINE" in str(a.get("status", "")).upper())
        in_match = sum(int(a.get("active_matches", 0) or 0) for a in accs)
        text = (
            f"📊 <b>Live Dashboard</b>\n\n"
            f"👥 Total accounts: <b>{len(accs)}</b>\n"
            f"🟢 Online: <b>{online}</b>\n"
            f"⚔️ Active matches: <b>{in_match}</b>\n"
            f"🏆 Total matches played: <b>{bot_state.total_matches}</b>\n"
            f"🎯 Matches started: <b>{bot_state.matches_started}</b>\n"
            f"✨ Glory: <b>{load_glory()}</b>\n"
            f"⏱ Uptime: <b>{int((__import__('time').time() - bot_state.start_time)/60)} min</b>\n"
        )
        kb = [[InlineKeyboardButton("🔄 Refresh", callback_data="live_dash")],
              [InlineKeyboardButton("⬅️ Back", callback_data="back_start")]]
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

    elif data == "active_teams":
        teams = load_all_team_files()
        if not teams:
            await q.edit_message_text("No active teams.", reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("⬅️ Back", callback_data="back_start")]]))
            return
        lines = ["🏰 <b>Active Teams</b>\n"]
        for t in teams[:10]:
            cid = t.get("clan_id", "?")
            gid = t.get("group_id", cid)
            reg = t.get("region", "?")
            cnt = t.get("count", 0)
            accs = t.get("accounts", [])
            live = 0
            for a in accs:
                rec = bot_state.get_account(a.get("uid")) or bot_state.get_account(a.get("account_id"))
                if rec and not rec.get("is_paused") and "ONLINE" in str(rec.get("status", "")).upper():
                    live += 1
            lines.append(f"• <b>{gid}</b> | Clan: {cid} | {reg} | Live: {live}/{cnt}")
        kb = [[InlineKeyboardButton("⬅️ Back", callback_data="back_start")]]
        await q.edit_message_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")

    elif data == "pause_all":
        if not _is_admin(uid):
            await q.answer("Admin only", show_alert=True); return
        for u in list(bot_state.accounts.keys()):
            bot_state.toggle_pause(u, True)
        await q.edit_message_text("🛑 All accounts paused.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_start")]]))

    elif data == "resume_all":
        if not _is_admin(uid):
            await q.answer("Admin only", show_alert=True); return
        for u in list(bot_state.accounts.keys()):
            bot_state.toggle_pause(u, False)
        await q.edit_message_text("▶️ All accounts resumed.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="back_start")]]))

    elif data == "back_start":
        user_state.pop(uid, None)
        kb = [
            [InlineKeyboardButton("⚔️ Guild Glory Bot", callback_data="guild_glory")],
            [InlineKeyboardButton("📊 Live Dashboard", callback_data="live_dash")],
            [InlineKeyboardButton("🏰 Active Teams", callback_data="active_teams")],
        ]
        if _is_admin(uid):
            kb.append([InlineKeyboardButton("🛑 Pause All", callback_data="pause_all")])
            kb.append([InlineKeyboardButton("▶️ Resume All", callback_data="resume_all")])
        await q.edit_message_text("🏠 <b>Main Menu</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    st = user_state.get(uid, {})
    if st.get("stage") != "wait_clan":
        await update.message.reply_text("Send /start to open menu.")
        return
    clan_id = update.message.text.strip()
    if not clan_id.isdigit() or len(clan_id) < 5:
        await update.message.reply_text("❌ Invalid Clan ID. Send digits only (min 5).")
        return
    if not _is_admin(uid):
        await update.message.reply_text("❌ Only admin can launch squads.")
        return

    region = st.get("region", "BD")
    user_state.pop(uid, None)

    if bot_state.creating:
        await update.message.reply_text("⚠️ Another squad is already being created. Please wait.")
        return

    await update.message.reply_text(
        f"🚀 Launching 4 guest accounts → Clan <b>{clan_id}</b> | Region <b>{region}</b>\n"
        f"Live logs will stream below...",
        parse_mode="HTML"
    )

    asyncio.create_task(br_engine.create_four_accounts(region, clan_id, count=4, password_prefix="JXE"))


async def log_broadcast_callback(message, level):
    """Called from bot_state.log() for each new log line."""
    if level not in ("success", "error"):
        return
    try:
        for admin_uid in [ADMIN_ID]:
            await _app.bot.send_message(
                chat_id=admin_uid,
                text=f"<b>[{level.upper()}]</b> {message[:3500]}",
                parse_mode="HTML",
            )
    except Exception:
        pass


async def log_streamer(context: ContextTypes.DEFAULT_TYPE):
    """Periodically post live dashboard to admin every 60s while creating."""
    if bot_state.creating:
        accs = list(bot_state.accounts.values())
        online = sum(1 for a in accs if not a.get("is_paused") and "ONLINE" in str(a.get("status", "")).upper())
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"🔄 <b>Live Status</b>\nOnline: {online}/{len(accs)}\nCreating: {bot_state.create_meta.get('stage_text','')}",
                parse_mode="HTML",
            )
        except Exception:
            pass


_app = None

def build_app():
    global _app
    _app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    _app.add_handler(CommandHandler("start", start_cmd))
    _app.add_handler(CallbackQueryHandler(button_handler))
    _app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    _app.job_queue.run_repeating(log_streamer, interval=60, first=60)
    bot_state.log_callback = lambda msg, lvl: asyncio.create_task(log_broadcast_callback(msg, lvl))
    return _app


async def run_bot():
    app = build_app()
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    return app
