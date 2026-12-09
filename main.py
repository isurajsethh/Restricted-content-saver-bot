import asyncio
try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

import json
import logging
import os
import time
from datetime import datetime, time as dtime
from typing import List, Optional

from aiohttp import web
from telegram import ReplyKeyboardRemove, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from cleanup import clean_temp_directory, safe_remove_file
from config import IST, PREMIUM_PLANS, UserPreferences, format_ist, now_ist, parse_duration_to_timedelta, store
from drive_service import extract_drive_folder_id
from formatters import render_completion_chart, render_live_status, render_skip_status
from keyboards import (
    all_media_mode_keyboard,
    ban_duration_keyboard,
    caption_menu_keyboard,
    custom_setting_keyboard,
    destination_keyboard,
    drive_setup_keyboard,
    extract_hub_keyboard,
    force_join_owner_keyboard,
    force_join_user_keyboard,
    give_premium_duration_keyboard,
    main_reply_keyboard,
    premium_plans_inline_keyboard,
    single_download_dest_keyboard,
    thumbnail_choice_keyboard,
    topic_transfer_three_mode_keyboard,
    user_actions_keyboard,
    users_grid_keyboard,
    vip_code_detail_keyboard,
    vip_code_mode_keyboard,
    vip_codes_grid_keyboard,
    vip_redeem_prompt_keyboard,
)
from userbot_service import (
    activate_exported_session,
    begin_phone_login,
    fetch_messages_range,
    get_active_user_client,
    parse_telegram_link,
    process_single_message,
    reset_user_client,
    submit_2fa_login,
    submit_otp_login,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("sanskari-content-saver")
class _RuntimeLogCapture(logging.Handler):
    def __init__(self, max_lines: int = 40):
        super().__init__()
        self.max_lines = max_lines
        self.lines = []

    def emit(self, record):
        try:
            msg = self.format(record)
            self.lines.append(msg)
            if len(self.lines) > self.max_lines:
                self.lines = self.lines[-self.max_lines:]
        except Exception:
            pass


_log_capture = _RuntimeLogCapture(max_lines=40)
_log_capture.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(_log_capture)



def free_trial_expired_message(uid: int) -> str:
    used = store.get_free_lifetime_used(uid)
    return (
        f"⚠️ *आपका Free Trial Plan समाप्त हो गया है!* (कुल इस्तेमाल: `{used} / 5` फ़ाइलें)\n\n"
        "कृपया *Premium Plan* लें।\n"
        "सभी *Premium Plans* की सूची देखने के लिए `/plan` कमांड डालें।\n\n"
        f"सहायता / प्रीमियम संपर्क: 👉 {store.support_bot}"
    )


def new_user_welcome_message(uid: int) -> str:
    if store.is_free_trial_expired(uid):
        return free_trial_expired_message(uid)
    rem_free = store.get_free_daily_remaining(uid)
    tot_lim = store.get_free_total_limit(uid)
    return (
        "🙏 *स्वागत है! यह Restricted Content Saver Bot है*\n\n"
        f"• आप *Single Download* से कुल *{tot_lim} किसी भी प्रकार की फ़ाइल* (Public या Private) डाउनलोड कर सकते हैं।\n"
        f"• आपके पास बचे हुए फ़्री ट्रायल डाउनलोड: *{rem_free} / {tot_lim}*\n"
        "• सभी *Premium Plans* की सूची देखने के लिए `/plan` कमांड डालें या नीचे *💎 Premium Plans* बटन दबाएं।\n\n"
        f"सहायता / प्रीमियम संपर्क: 👉 {store.support_bot}"
    )


def plans_list_message() -> str:
    lines = ["💎 *हमारे Premium Plans की सूची:*", "━━━━━━━━━━━━━━━━━━━━━━"]
    for pl in PREMIUM_PLANS:
        lines.append(f"• *{pl['label']}* — *{pl['price']}*")
    lines.append("\n👇 *जिस Plan को आपको लेना है, उस पर Click करें (सीधे @Sanskari_DM_Bot पर मैसेज जाएगा):*")
    return "\n".join(lines)


def support_message_text() -> str:
    return (
        "🆘 *सपोर्ट और सहायता*\n\n"
        "किसी भी समस्या, प्रीमियम प्लान लेने या सहायता के लिए संपर्क करें:\n"
        f"👉 {store.support_bot}"
    )


def maintenance_notice_text() -> str:
    return (
        "🛠 *Maintenance Mode ON*\n\n"
        "बॉट में अभी अपडेट / मेंटेनेंस चल रहा है। कृपया थोड़ी देर बाद दोबारा कोशिश करें।\n"
        f"संपर्क करें: {store.support_bot}"
    )


def get_dest_label(prefs: UserPreferences) -> str:
    if prefs.destination == "drive":
        mode_txt = "Naya Folder" if prefs.drive_folder_mode == "new" else "Purana Folder"
        return f"Google Drive ({mode_txt})"
    if prefs.destination == "channel":
        t_part = f" / Topic {prefs.target_topic_id}" if prefs.target_topic_id else ""
        return f"Target Channel ({prefs.target_chat_id or 'Not Set'}{t_part})"
    return "Direct Chat"


def format_plan_validity(uid: int) -> str:
    if store.is_owner(uid):
        return "👑 *Owner Account* — Unlimited Lifetime Access"
    if uid in store.admins:
        return "🛡️ *Admin Account* — Unlimited Admin Access"
    plan = store.premium_users.get(uid)
    if not plan or not store.has_active_premium(uid):
        rem_free = store.get_free_daily_remaining(uid)
        if rem_free <= 0:
            return free_trial_expired_message(uid)
        tot_l = store.get_free_total_limit(uid)
        return (
            f"🆓 *Free Trial Plan* — बचे हुए Single Downloads: *{rem_free} / {tot_l}*\n"
            f"Premium प्लान के लिए `/plan` भेजें या संपर्क करें: {store.support_bot}"
        )
    exp = datetime.fromisoformat(plan["expires_at"])
    rem_delta = exp - now_ist()
    days_left = max(0, rem_delta.days)
    hours_left = max(0, rem_delta.seconds // 3600)
    warn_line = ""
    if days_left <= 5:
        warn_line = f"\n\n⚠️ *चेतावनी:* आपके प्लान में केवल *{days_left} दिन* बाकी हैं! रिन्यू करने के लिए {store.support_bot} पर संपर्क करें।"
    return (
        "👑 *आपका VIP / Premium प्लान स्टेटस*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• कोड / स्रोत: `{plan.get('code')}`\n"
        f"• प्लान अवधि: `{plan.get('days')}`\n"
        f"• एक्टिव हुआ: `{plan.get('activated_str')}`\n"
        f"• एक्सपायरी: `{plan.get('expires_str')}`\n"
        f"• बाकी समय: *{days_left} दिन, {hours_left} घंटे* बाकी"
        f"{warn_line}"
    )


def _keyboard_for_user(uid: int):
    return main_reply_keyboard(
        is_owner=store.is_owner(uid),
        is_admin=uid in store.admins,
        has_premium_plan=store.has_active_premium(uid),
        maintenance_on=store.maintenance_mode,
        sleep_on=store.sleep_mode,
    )


async def check_user_force_join(bot, user_id: int) -> List[dict]:
    if store.is_owner(user_id) or not store.force_join_channels:
        return []
    missing = []
    for ch in store.force_join_channels:
        cid = ch.get("chat_id")
        if not cid:
            continue
        try:
            member = await bot.get_chat_member(chat_id=cid, user_id=user_id)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            missing.append(ch)
    return missing


async def enforce_access_gate(update: Update, context: ContextTypes.DEFAULT_TYPE, allow_free_tier: bool = False) -> bool:
    user = update.effective_user
    if not user:
        return False
    uid = int(user.id)
    store.record_user(user)
    store.save_state()

    if store.is_banned(uid):
        if update.message:
            await update.message.reply_text("⛔ आपका अकाउंट बैन कर दिया गया है।")
        elif update.callback_query:
            await update.callback_query.answer("आपका अकाउंट बैन है।", show_alert=True)
        return False

    if store.is_muted(uid):
        if update.message:
            await update.message.reply_text("🔇 आपको बॉट में Mute कर दिया गया है।")
        elif update.callback_query:
            await update.callback_query.answer("🔇 आप Mute हैं।", show_alert=True)
        return False

    if store.maintenance_mode and not store.is_owner(uid):
        if update.message:
            await update.message.reply_text(maintenance_notice_text(), parse_mode=ParseMode.MARKDOWN)
        elif update.callback_query:
            await update.callback_query.answer("🛠 Maintenance Mode ON है। कृपया बाद में कोशिश करें।", show_alert=True)
        return False

    missing = await check_user_force_join(context.bot, uid)
    if missing:
        txt = (
            "🔒 *बॉट इस्तेमाल करने के लिए पहले नीचे दिए गए सभी चैनल और ग्रुप जॉइन करना अनिवार्य है!*\n\n"
            "जॉइन करने के बाद *✅ Joined / Verify करें* दबाएं:"
        )
        if update.message:
            await update.message.reply_text(txt, parse_mode=ParseMode.MARKDOWN, reply_markup=force_join_user_keyboard(missing))
        elif update.callback_query:
            await update.callback_query.answer("पहले सभी चैनल/ग्रुप जॉइन करें!", show_alert=True)
            if update.callback_query.message:
                await update.callback_query.message.reply_text(
                    txt, parse_mode=ParseMode.MARKDOWN, reply_markup=force_join_user_keyboard(missing)
                )
        return False

    if not allow_free_tier and not store.is_authorized(uid):
        if update.message:
            await update.message.reply_text(new_user_welcome_message(uid), parse_mode=ParseMode.MARKDOWN)
            await update.message.reply_text(
                plans_list_message(),
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=premium_plans_inline_keyboard(store.support_bot),
            )
        return False

    return True


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)

    if context.args and store.is_owner(uid):
        arg0 = context.args[0].strip()
        if arg0.startswith("save_"):
            token = arg0[5:].strip()
            item = store.saved_items.get(token)
            if not item:
                await update.message.reply_text("❌ यह सेव लिंक नहीं मिला या हटा दिया गया है।")
                return
            try:
                copied = await context.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=item["chat_id"],
                    message_id=item["message_id"],
                )
                key = f"{uid}_{copied.message_id}"
                store.pending_auto_delete[key] = {
                    "chat_id": uid,
                    "message_id": copied.message_id,
                }
                store.pending_action[uid] = "await_autodel_duration"
                store.pending_payload[uid] = {"del_key": key}
                await update.message.reply_text(
                    "⏳ *Auto-Delete समय अवधि लिखें:*\n"
                    "यह मीडिया कितने समय बाद ऑटो-डिलीट हो जाए?\n"
                    "उदाहरण: `1m`, `5m`, `1h`, `2h`, `1d`",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception as exc:
                await update.message.reply_text(f"❌ मीडिया खोलने में त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
            return

    if not await enforce_access_gate(update, context, allow_free_tier=True):
        return

    welcome_txt = new_user_welcome_message(uid)
    banner_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "banner.jpg")
    banner_sent_with_caption = False
    if os.path.exists(banner_path):
        try:
            with open(banner_path, "rb") as bf:
                await update.message.reply_photo(
                    photo=bf,
                    caption=welcome_txt[:1024],
                    parse_mode=ParseMode.MARKDOWN,
                )
            banner_sent_with_caption = True
        except Exception:
            banner_sent_with_caption = False

    if not banner_sent_with_caption:
        await update.message.reply_text(welcome_txt, parse_mode=ParseMode.MARKDOWN)
    await update.message.reply_text(
        plans_list_message(),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=premium_plans_inline_keyboard(store.support_bot),
    )

    if store.is_authorized(uid):
        role = "Owner" if store.is_owner(uid) else ("Admin" if uid in store.admins else "VIP Premium")
        m_tag = " | 🛠 Maintenance: ON" if (store.is_owner(uid) and store.maintenance_mode) else ""
        await update.message.reply_text(
            f"✅ *Bot Ready ({role}{m_tag})*\nनीचे आपके रोल के अनुसार बटन मेनू सक्रिय है।",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=_keyboard_for_user(uid),
        )
    else:
        if store.is_free_trial_expired(uid):
            await update.message.reply_text(
                free_trial_expired_message(uid),
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=_keyboard_for_user(uid),
            )
        else:
            rem_f = store.get_free_daily_remaining(uid)
            tot_l = store.get_free_total_limit(uid)
            await update.message.reply_text(
                f"🆓 *Free Trial Mode:* आपके पास कुल *{rem_f} / {tot_l}* Single Downloads बाकी हैं।",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=_keyboard_for_user(uid),
            )


async def cmd_plan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    await update.message.reply_text(
        plans_list_message(),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=premium_plans_inline_keyboard(store.support_bot),
    )


async def cmd_sleep(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह सेटिंग सिर्फ़ Owner के लिए है।")
        return
    store.sleep_mode = not store.sleep_mode
    store.save_state()
    state_str = "ON 💤 (बॉट Sleep Mode में है)" if store.sleep_mode else "OFF ⚡ (बॉट Sleep Mode से बाहर है)"
    await update.message.reply_text(
        f"💤 *Sleep Mode:* {state_str}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=_keyboard_for_user(uid),
    )


async def cmd_maintenance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह सेटिंग सिर्फ़ Owner के लिए है।")
        return
    store.maintenance_mode = not store.maintenance_mode
    store.save_state()
    state_str = "ON ✅ (Non-owners को Maintenance मैसेज दिखेगा)" if store.maintenance_mode else "OFF ❌ (बॉट सामान्य रूप से चालू है)"
    await update.message.reply_text(
        f"🛠 *Maintenance Mode:* {state_str}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=_keyboard_for_user(uid),
    )


import secrets


async def _auto_delete_worker(context: ContextTypes.DEFAULT_TYPE) -> None:
    job_data = context.job.data or {}
    chat_id = job_data.get("chat_id")
    message_id = job_data.get("message_id")
    if chat_id and message_id:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception:
            pass
    clean_temp_directory(store.temp_dir)


async def cmd_setsavechannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner के लिए है।")
        return
    if context.args:
        try:
            store.save_channel_id = int(context.args[0].strip())
            store.save_state()
            await update.message.reply_text(f"🗄 Save Channel सेट: `{store.save_channel_id}`", parse_mode=ParseMode.MARKDOWN)
            return
        except ValueError:
            pass
    store.pending_action[uid] = "await_save_channel_id"
    await update.message.reply_text("🗄 स्टोरेज चैनल की Chat ID भेजें (जैसे `-1001234567890`):", parse_mode=ParseMode.MARKDOWN)


async def cmd_save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner के लिए है।")
        return
    if not store.save_channel_id:
        await update.message.reply_text("⚠️ पहले `/setsavechannel` से स्टोरेज चैनल ID सेट करें और बॉट को उसमें Admin बनाएं।", parse_mode=ParseMode.MARKDOWN)
        return
    replied = update.message.reply_to_message
    if not replied:
        await update.message.reply_text("⚠️ किसी फ़ाइल या मीडिया मैसेज के **Reply** में `/save` भेजें।", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        copied = await context.bot.copy_message(
            chat_id=store.save_channel_id,
            from_chat_id=replied.chat.id,
            message_id=replied.message_id,
            caption=replied.caption,
        )
        token = secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:10]
        store.saved_items[token] = {
            "chat_id": store.save_channel_id,
            "message_id": copied.message_id,
        }
        store.save_state()
        bot_username = (await context.bot.get_me()).username
        unique_link = f"https://t.me/{bot_username}?start=save_{token}"
        await update.message.reply_text(
            f"✅ *स्टोरेज चैनल में सेव हो गया!*\n\n🔗 *आपका यूनिक लिंक:*\n`{unique_link}`",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ सेव करने में त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
    finally:
        clean_temp_directory(store.temp_dir)

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    text = (
        "📖 *बॉट फीचर्स और कमांड्स (हिंदी गाइड)*\n\n"
        "• `/start` — बॉट शुरू करें और मेनू खोलें\n"
        "• `/plan` — सभी Premium Plans की सूची देखें\n"
        "• `/myplan` — अपने प्लान की वैलिडिटी और बचे हुए दिन देखें\n"
        "• `/single` — सिंगल फ़ाइल डाउनलोड करें (Free: 2/दिन, VIP/Admin: Unlimited)\n"
        "• `/allmedia` और `/grouptopictransfer` — All Media व Topic Transfer (VIP/Admin/Owner)\n"
        "• `/login` और `/logout` — मोबाइल + OTP + 2FA लॉगिन/लॉगआउट\n"
        "• `/settarget`, `/dest`, `/drive`, `/settings`, `/caption`, `/thumb`, `/filter`, `/dupskip`\n"
        "• `/status`, `/pause`, `/resume`, `/stop`, `/cancel`, `/errors`, `/clean`\n"
        "• `/users`, `/givepremium`, `/maintenance`, `/premium`, `/codes`, `/forcejoin`, `/stats`, `/ban`, `/unban`, `/broadcast` (Owner)\n"
        f"• `/support` — संपर्क करें: {store.support_bot}"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=_keyboard_for_user(uid))


async def cmd_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    await update.message.reply_text(support_message_text(), parse_mode=ParseMode.MARKDOWN)


async def cmd_myplan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    await update.message.reply_text(format_plan_validity(uid), parse_mode=ParseMode.MARKDOWN)


async def cmd_hide(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    await update.message.reply_text("🙈 रिप्लाई कीबोर्ड छिपा दिया गया है। दोबारा खोलने के लिए `/start` भेजें।", parse_mode=ParseMode.MARKDOWN, reply_markup=ReplyKeyboardRemove())


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    t0 = time.monotonic()
    msg = await update.message.reply_text("🏓 Pong! जांच रहा हूँ...")
    ms = int((time.monotonic() - t0) * 1000)
    await msg.edit_text(f"🏓 *Pong!* Bot Live है | Latency: `{ms} ms`", parse_mode=ParseMode.MARKDOWN)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    chat_id = update.message.chat.id
    user_id = update.effective_user.id
    topic_id = getattr(update.message, "message_thread_id", None)
    lines = [f"👤 *User ID:* `{user_id}`", f"💬 *Chat ID:* `{chat_id}`"]
    if topic_id:
        lines.append(f"🧵 *Topic ID:* `{topic_id}`")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def cmd_login(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    if not store.api_id or not store.api_hash:
        await update.message.reply_text(
            "⚠️ पहले Render Environment Variables में `API_ID` और `API_HASH` सेट करें, फिर `🔐 Login` दबाएं।",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    attempts = store.login_attempts.get(uid, 0) + 1
    store.login_attempts[uid] = attempts
    if not store.is_owner(uid) and attempts > 6:
        await update.message.reply_text("⚠️ बहुत ज़्यादा लॉगिन प्रयास किए गए हैं। कृपया बाद में कोशिश करें।")
        return

    store.pending_action[uid] = "await_login_phone"
    store.pending_payload[uid] = {}
    await update.message.reply_text(
        "📱 *Telegram Login*\n"
        "कृपया अपना *मोबाइल नंबर* देश के कोड के साथ भेजें (जैसे `+919876543210`):",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_logout(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    await reset_user_client(uid)
    await update.message.reply_text("🔓 आपका Telegram Session लॉगआउट कर दिया गया है।")


# ---------------- OWNER USERS DIRECTORY & GIVE PREMIUM ---------------- #

async def _send_users_page(msg_obj, page: int = 0, edit: bool = False) -> None:
    items = sorted(store.known_users.items(), key=lambda kv: kv[0])
    if not items:
        txt = "📭 अभी तक कोई यूज़र दर्ज नहीं है।"
        if edit:
            await msg_obj.edit_text(txt)
        else:
            await msg_obj.reply_text(txt)
        return
    per_page = 6
    max_page = max(0, (len(items) - 1) // per_page)
    page = max(0, min(page, max_page))
    txt = (
        f"👥 *Users Directory* (Page `{page + 1}/{max_page + 1}` | Total: `{len(items)}`)\n"
        "किसी भी यूज़र बटन पर क्लिक करके Ban, Mute, Unban, Logout या Give Premium करें:"
    )
    kb = users_grid_keyboard(items, page=page)
    if edit:
        await msg_obj.edit_text(txt, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)
    else:
        await msg_obj.reply_text(txt, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)


async def cmd_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह बटन/कमांड सिर्फ़ Owner के लिए है।")
        return
    await _send_users_page(update.message, page=0, edit=False)


async def cmd_givepremium(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह बटन/कमांड सिर्फ़ Owner के लिए है।")
        return
    store.pending_action[uid] = "await_giveprem_uid"
    store.pending_payload[uid] = {}
    await update.message.reply_text(
        "💎 *Give Premium*\n"
        "जिस यूज़र को Premium देना है, उसकी *Numerical User ID* भेजें:",
        parse_mode=ParseMode.MARKDOWN,
    )


def _format_user_card(target_uid: int) -> str:
    info = store.known_users.get(target_uid, {"name": "User", "username": ""})
    name = info.get("name") or "User"
    uname = info.get("username") or "None"
    status_tags = []
    if store.is_owner(target_uid):
        status_tags.append("Owner")
    if target_uid in store.admins:
        status_tags.append("Admin")
    if store.has_active_premium(target_uid):
        status_tags.append("VIP Active")
    if store.is_banned(target_uid):
        status_tags.append("Banned")
    if store.is_muted(target_uid):
        status_tags.append("Muted")
    logged_in = "✅ Yes" if (target_uid in store.user_sessions) else "❌ No"
    role_txt = ", ".join(status_tags) if status_tags else "Free User"
    rem_dl = store.get_free_daily_remaining(target_uid)
    tot_dl = store.get_free_total_limit(target_uid)
    bonus_dl = store.get_bonus_downloads(target_uid)
    return (
        f"👤 *User Details*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• *नाम:* {name}\n"
        f"• *Username:* {uname}\n"
        f"• *Numerical ID:* `{target_uid}`\n"
        f"• *Status:* *{role_txt}*\n"
        f"• *Downloads Left:* *{rem_dl} / {tot_dl}* (Bonus: `+{bonus_dl}`)\n"
        f"• *Telegram Login:* {logged_in}"
    )


# ---------------- TARGET, DRIVE & CUSTOM SETTINGS ---------------- #


from telegram import InlineKeyboardButton, InlineKeyboardMarkup


def _target_manage_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚪 Bot Ko Is Channel Se Leave Karwayen", callback_data=f"leave_target:{chat_id}")],
        [InlineKeyboardButton("🔄 Naya Invite Link Banayen", callback_data=f"relink_target:{chat_id}")],
    ])


async def _configure_target_channel_with_invite(context: ContextTypes.DEFAULT_TYPE, prefs: UserPreferences, raw_chat_id: int, topic_id: Optional[int] = None) -> str:
    prefs.target_chat_id = int(raw_chat_id)
    prefs.target_topic_id = int(topic_id) if topic_id is not None else None
    prefs.destination = "channel"

    ch_title = "Channel / Group"
    ch_username = "None (Private)"
    invite_link = "नहीं बन सका (Bot को Invite Link परमिशन दें)"

    try:
        ch_obj = await context.bot.get_chat(prefs.target_chat_id)
        ch_title = getattr(ch_obj, "title", None) or getattr(ch_obj, "full_name", None) or ch_title
        if getattr(ch_obj, "username", None):
            ch_username = f"@{ch_obj.username}"
    except Exception:
        pass

    try:
        inv = await context.bot.create_chat_invite_link(chat_id=prefs.target_chat_id)
        invite_link = getattr(inv, "invite_link", None) or invite_link
    except Exception:
        try:
            exp_link = await context.bot.export_chat_invite_link(chat_id=prefs.target_chat_id)
            if exp_link:
                invite_link = exp_link
        except Exception:
            pass

    topic_line = f"• *Topic ID:* `{prefs.target_topic_id}`\n" if prefs.target_topic_id else ""
    return (
        "🎯 *Target Channel Set हो गया!*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"• *नाम:* {ch_title}\n"
        f"• *Username:* `{ch_username}`\n"
        f"• *Numerical ID:* `{prefs.target_chat_id}`\n"
        f"{topic_line}"
        f"• *Invite Link:* `{invite_link}`"
    )


async def cmd_leavetarget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    prefs = store.get_prefs(uid)
    if not prefs.target_chat_id:
        await update.message.reply_text("⚠️ अभी कोई Target Channel सेट नहीं है।")
        return
    old_id = prefs.target_chat_id
    try:
        await context.bot.leave_chat(chat_id=old_id)
    except Exception:
        pass
    prefs.target_chat_id = None
    prefs.target_topic_id = None
    if prefs.destination == "channel":
        prefs.destination = "chat"
    await update.message.reply_text(f"🚪 Bot `{old_id}` से Leave हो गया और Target Channel हटा दिया गया।", parse_mode=ParseMode.MARKDOWN)


async def cmd_settarget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    prefs = store.get_prefs(uid)
    if context.args:
        try:
            cid = int(context.args[0].strip())
            tid = int(context.args[1].strip()) if len(context.args) > 1 else None
            info_txt = await _configure_target_channel_with_invite(context, prefs, cid, tid)
            await update.message.reply_text(
                info_txt,
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=_target_manage_keyboard(cid),
            )
            return
        except ValueError:
            await update.message.reply_text("⚠️ सही ID दें। उदाहरण: `/settarget -1001234567890`", parse_mode=ParseMode.MARKDOWN)
            return
    store.pending_action[uid] = "await_target_id"
    await update.message.reply_text(
        "🎯 *Target Channel / Group Set करें*\nTarget Chat ID भेजें (जैसे `-1001234567890` या `-1001234567890 42`):",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_dest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    prefs = store.get_prefs(uid)
    await update.message.reply_text(
        f"🎯 *वर्तमान Destination:* `{get_dest_label(prefs)}`\nनया विकल्प चुनें:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=destination_keyboard(),
    )


async def cmd_drive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    prefs = store.get_prefs(uid)
    cred_status = "Configured ✅ (Your Personal Drive)" if prefs.drive_credentials else "Not Set ❌"
    await update.message.reply_text(
        "☁️ *Personal Google Drive Setup*\n"
        f"• Drive JSON: `{cred_status}`\n"
        f"• Folder ID: `{prefs.drive_folder_id or 'Root / Not Set'}`\n"
        f"• Folder Mode: `{prefs.drive_folder_mode}`\n"
        f"• Custom New Folder: `{prefs.drive_custom_folder_name or 'None'}`",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=drive_setup_keyboard(bool(prefs.drive_credentials)),
    )


async def _show_custom_settings_menu(msg_obj, uid: int, sample_caption_preview: Optional[str] = None) -> None:
    s = store.get_prefs(uid)
    cap_box = ""
    if sample_caption_preview is not None:
        cap_box = f"\n📝 *वीडियो का मौजूदा Caption:*\n`{sample_caption_preview or '(कोई Caption नहीं)'}`\n"
    await msg_obj.reply_text(
        "⚙️ *Custom Setting Panel*\n"
        f"• Sample Link: `{s.sample_link or 'None'}`\n"
        f"• Caption Mode: `{s.caption_mode}`\n"
        f"• Thumbnail Mode: `{s.thumb_mode}` (`{s.thumb_path or 'No Thumb'}`)\n"
        f"• File Filter: `{s.file_filter.upper()}` | Dup Skip: `{'ON' if s.duplicate_skip else 'OFF'}`"
        f"{cap_box}",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=custom_setting_keyboard(
            s.file_filter, s.duplicate_skip, s.auto_skip_errors, bool(s.sample_link)
        ),
    )


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    store.pending_action[uid] = "await_settings_sample_link"
    store.pending_payload[uid] = {}
    await update.message.reply_text(
        "🎬 *Custom Setting शुरू करें:*\n"
        "कृपया किसी एक *वीडियो या मीडिया का लिंक* भेजें (Public लिंक या Login के बाद Private लिंक)।\n"
        "उसका कैप्शन दिखाकर नीचे एडिट और *Save* बटन खुल जाएंगे:",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_pro(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    store.pending_action[uid] = "await_vip_redeem_code"
    await update.message.reply_text("🎟 *कृपया प्रीमियम कोड दर्ज करें:*", parse_mode=ParseMode.MARKDOWN)


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    uid = int(update.effective_user.id)
    old_p = store.get_prefs(uid)
    safe_remove_file(old_p.thumb_path)
    store.user_prefs[uid] = UserPreferences()
    store.pending_action.pop(uid, None)
    store.pending_payload.pop(uid, None)
    await update.message.reply_text(
        "🔄 *Reset पूरा!* Target Channel, Thumbnail, Link, Caption और Custom Settings सब रीसेट/हटा दिए गए हैं।",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    t0 = store.task.started_at or time.monotonic()
    elapsed = time.monotonic() - t0
    summary = render_completion_chart(
        mode_label=store.task.mode_label or "Restart / Refresh",
        dest_label=get_dest_label(store.get_prefs(uid)),
        total_found=store.task.total_count,
        uploaded_count=store.task.uploaded_count,
        drive_count=store.task.drive_count,
        skipped_count=store.task.skipped_count,
        error_count=store.task.error_count,
        elapsed_seconds=elapsed,
        error_logs=store.task.error_logs,
        stopped_early=True,
    )
    store.task.stopped = True
    store.task.cancelled = True
    store.task.paused = False
    store.task.active = False
    store.pending_action.clear()
    store.pending_payload.clear()
    await reset_user_client(uid)
    clean_temp_directory(store.temp_dir)
    await update.message.reply_text(summary)
    await update.message.reply_text(
        "♻️ *सिस्टम Restart / Refresh हो गया है!* सभी चल रहे काम बंद, सेशन लॉगआउट और टेम्प फ़ाइलें साफ़ हो गई हैं।",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=_keyboard_for_user(uid),
    )


async def cmd_caption(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    s = store.get_prefs(int(update.effective_user.id))
    await update.message.reply_text(f"✏️ *Caption Rules* (`{s.caption_mode}`):", parse_mode=ParseMode.MARKDOWN, reply_markup=caption_menu_keyboard())


async def cmd_thumb(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    s = store.get_prefs(int(update.effective_user.id))
    await update.message.reply_text(f"🖼 *Thumbnail Settings* (`{s.thumb_mode}`):", parse_mode=ParseMode.MARKDOWN, reply_markup=thumbnail_choice_keyboard())


async def cmd_filter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    s = store.get_prefs(int(update.effective_user.id))
    if context.args and context.args[0].lower() in ("all", "pdf", "video"):
        s.file_filter = context.args[0].lower()
        await update.message.reply_text(f"🗂 File Filter सेट: *{s.file_filter.upper()}*", parse_mode=ParseMode.MARKDOWN)
        return
    await update.message.reply_text("🗂 `/filter all`, `/filter pdf`, या `/filter video` भेजें।", parse_mode=ParseMode.MARKDOWN)


async def cmd_dupskip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    s = store.get_prefs(int(update.effective_user.id))
    s.duplicate_skip = not s.duplicate_skip
    await update.message.reply_text(f"♻️ Duplicate Skip: *{'ON' if s.duplicate_skip else 'OFF'}*", parse_mode=ParseMode.MARKDOWN)


async def cmd_livelog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    uid = int(update.effective_user.id)
    if not store.is_admin(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner और Admin के लिए है।")
        return
    t = store.task
    status_line = (
        f"[LIVE] Stage={t.stage} | {t.current_index}/{max(1, t.total_count)} | "
        f"{t.percent:.0f}% | File={t.current_file or 'None'}"
        if t.active
        else f"[IDLE] LastMode={t.mode_label or 'None'} | Uploaded={t.uploaded_count} | Errors={t.error_count}"
    )
    captured = list(_log_capture.lines[-15:])
    extra_errs = list((t.error_logs or store.last_error_logs)[-10:])
    combined = [status_line] + captured + extra_errs
    log_payload = "\n".join(combined)
    await update.message.reply_text(
        "📜 *Render Live Log (कॉपी करने के लिए नीचे बॉक्स पर टैप करें):*\n"
        f"```text\n{log_payload[:3500]}\n```",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    t = store.task
    if not t.active:
        await update.message.reply_text("📊 अभी कोई लाइव टास्क नहीं चल रहा है।")
        return
    icon = "⏸" if t.paused else ("☁️" if "Drive" in t.stage else ("⬆️" if "Upload" in t.stage else "⬇️"))
    await update.message.reply_text(
        render_live_status(
            icon,
            "Paused" if t.paused else t.stage,
            t.current_index,
            t.total_count,
            t.current_file,
            t.percent,
            t.speed_bps,
            t.eta_seconds,
            t.transferred_bytes,
            t.total_bytes,
            t.dest_label,
        )
    )


async def cmd_pause(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    store.task.paused = True
    await update.message.reply_text("⏸ टास्क रोक दिया गया है।")


async def cmd_resume(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    store.task.paused = False
    await update.message.reply_text("▶️ टास्क दोबारा शुरू हो गया है।")


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    store.pending_action.pop(uid, None)
    store.pending_payload.pop(uid, None)
    if store.task.active:
        store.task.stopped = True
        store.task.cancelled = True
        store.task.paused = False
        await update.message.reply_text("🛑 सभी चल रहे काम रोके जा रहे हैं — तुरंत Summary Chart बन रहा है...")
    else:
        clean_temp_directory(store.temp_dir)
        chart = render_completion_chart(
            mode_label="Stopped (No Active Queue)",
            dest_label=get_dest_label(store.get_prefs(uid)),
            total_found=0,
            uploaded_count=0,
            drive_count=0,
            skipped_count=0,
            error_count=0,
            elapsed_seconds=0.0,
            error_logs=[],
            stopped_early=True,
        )
        await update.message.reply_text(chart)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    uid = int(update.effective_user.id)
    store.task.cancelled = True
    store.task.paused = False
    store.pending_action.pop(uid, None)
    store.pending_payload.pop(uid, None)
    clean_temp_directory(store.temp_dir)
    await update.message.reply_text("🛑 टास्क रद्द कर दिया गया और टेम्प फ़ाइलें साफ़ कर दी गईं।")


async def cmd_errors(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    logs = store.task.error_logs or store.last_error_logs
    if not logs:
        await update.message.reply_text("✅ कोई Skip या Error लॉग दर्ज नहीं है।")
        return
    await update.message.reply_text("⚠️ *SKIP / ERROR LOG SUMMARY*\n" + "\n".join(logs[:25]), parse_mode=ParseMode.MARKDOWN)


async def cmd_clean(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    keep = {os.path.abspath(p.thumb_path) for p in store.user_prefs.values() if p.thumb_path}
    removed = clean_temp_directory(store.temp_dir, keep_files=keep)
    await update.message.reply_text(f"🧹 Temp cleanup पूरा! `{removed}` आइटम हटाए गए।", parse_mode=ParseMode.MARKDOWN)


# ---------------- OWNER-ONLY VIP CODES, FORCE JOIN & ADMIN ---------------- #

async def cmd_premium(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner के लिए है।")
        return
    store.pending_action[uid] = "await_vip_user_count"
    store.pending_payload[uid] = {}
    await update.message.reply_text(
        "🎟 *VIP Code Generator*\nयह कोड *कितने यूज़र्स* के लिए बनाना है? संख्या भेजें (जैसे `1`, `5`, `10`):",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_codes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner के लिए है।")
        return
    if not store.vip_codes:
        await update.message.reply_text("📭 अभी तक कोई VIP कोड जनरेट नहीं हुआ है। `/premium` से बनाएं।")
        return
    await update.message.reply_text(
        f"🗂 *सभी VIP Codes ({len(store.vip_codes)})*\nकिसी भी कोड पर क्लिक करें:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=vip_codes_grid_keyboard(store.vip_codes),
    )


async def cmd_forcejoin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)
    if not store.is_owner(uid):
        await update.message.reply_text("⛔ यह कमांड सिर्फ़ Owner के लिए है।")
        return
    await update.message.reply_text(
        f"📢 *Force Join Management* (कुल चैनल/ग्रुप: `{len(store.force_join_channels)}`)",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=force_join_owner_keyboard(),
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    active_prem = sum(1 for u in list(store.premium_users.keys()) if store.has_active_premium(u))
    used_codes = sum(1 for c in store.vip_codes.values() if c.get("redemptions"))
    unused_codes = len(store.vip_codes) - used_codes
    await update.message.reply_text(
        "📈 *Bot Statistics*\n"
        f"• Total Users: `{len(store.known_users)}`\n"
        f"• Active VIP Users: `{active_prem}`\n"
        f"• Admins: `{len(store.admins)}` | Banned: `{len(store.banned_users)}` | Muted: `{len(store.muted_users)}`\n"
        f"• Force Join Channels: `{len(store.force_join_channels)}`\n"
        f"• VIP Codes: `{len(store.vip_codes)}` (Used: `{used_codes}` | Unused: `{unused_codes}`)",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    store.pending_action[int(user.id)] = "await_ban_user"
    await update.message.reply_text("🚫 बैन करने वाले यूज़र की Numerical ID भेजें।")


async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    store.pending_action[int(user.id)] = "await_unban_user"
    await update.message.reply_text("✅ अनबैन करने वाले यूज़र की Numerical ID भेजें।")


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    uid = int(user.id)
    text = " ".join(context.args).strip() if context.args else ""
    if not text:
        store.pending_action[uid] = "await_broadcast_text"
        await update.message.reply_text("📣 Broadcast करने के लिए मैसेज भेजें:")
        return
    await _run_broadcast(update, context, text)


async def _run_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    sent = 0
    failed = 0
    for uid in list(store.known_users.keys()):
        try:
            await context.bot.send_message(chat_id=uid, text=text)
            sent += 1
        except Exception:
            failed += 1
    if update.message:
        await update.message.reply_text(f"📣 Broadcast पूरा: Sent `{sent}` | Failed `{failed}`", parse_mode=ParseMode.MARKDOWN)


async def cmd_addadmin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    store.pending_action[int(user.id)] = "await_add_admin"
    await update.message.reply_text("➕ नए Admin की numerical User ID भेजें।")


async def cmd_removeadmin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message or not store.is_owner(user.id):
        return
    store.pending_action[int(user.id)] = "await_remove_admin"
    await update.message.reply_text("➖ हटाने वाले Admin की numerical User ID भेजें।")


async def cmd_adminlist(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    admin_lines = [f"• `{aid}`" for aid in sorted(store.admins)] or ["• कोई अतिरिक्त Admin नहीं"]
    await update.message.reply_text(f"📋 *Owner & Admins*\n• Owner: `{store.owner_id}`\n" + "\n".join(admin_lines), parse_mode=ParseMode.MARKDOWN)


# ---------------- EXTRACTION & TRANSFER FLOWS ---------------- #

async def start_extract_hub(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not await enforce_access_gate(update, context, allow_free_tier=False):
        return
    await update.message.reply_text("📦 *Extract Mode चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=extract_hub_keyboard())


async def start_single_flow(update: Update, context: Optional[ContextTypes.DEFAULT_TYPE] = None) -> None:
    if not update.message:
        return
    uid = int(update.effective_user.id)
    if context and not await enforce_access_gate(update, context, allow_free_tier=True):
        return
    if store.is_free_trial_expired(uid):
        await update.message.reply_text(
            free_trial_expired_message(uid),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=premium_plans_inline_keyboard(store.support_bot),
        )
        return
    await update.message.reply_text(
        "🔗 *Single Download कहाँ भेजना है चुनें:*",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=single_download_dest_keyboard(),
    )


async def start_allmedia_flow(update: Update, context: Optional[ContextTypes.DEFAULT_TYPE] = None) -> None:
    if not update.message or (context and not await enforce_access_gate(update, context, allow_free_tier=False)):
        return
    await update.message.reply_text("📥 *All Media Mode चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=all_media_mode_keyboard())


async def start_topic_flow(update: Update, context: Optional[ContextTypes.DEFAULT_TYPE] = None) -> None:
    if not update.message or (context and not await enforce_access_gate(update, context, allow_free_tier=False)):
        return
    await update.message.reply_text(
        "🧵 *Group Topic Transfer Mode चुनें:*",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=topic_transfer_three_mode_keyboard(),
    )


async def _execute_transfer_batch(
    update: Update,
    actor_user_id: int,
    mode_label: str,
    chat_ref: object,
    start_id: Optional[int] = None,
    end_id: Optional[int] = None,
    create_all_topics: bool = False,
    override_dest: Optional[str] = None,
    is_single_quota_task: bool = False,
) -> None:
    msg_obj = update.message or (update.callback_query.message if update.callback_query else None)
    if not msg_obj:
        return

    prefs = store.get_prefs(actor_user_id)
    active_dest_mode = override_dest or prefs.destination

    user_client = await get_active_user_client(actor_user_id)
    if user_client is None:
        await msg_obj.reply_text(
            "⚠️ प्राइवेट/हिस्ट्री चैनल से फ़ाइल निकालने के लिए पहले `🔐 Login` से मोबाइल + OTP लॉगिन पूरा करें।",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    if active_dest_mode == "drive" and not prefs.drive_credentials:
        await msg_obj.reply_text("⚠️ आपका Google Drive JSON सेट नहीं है। `☁️ Drive Mode` से सेट करें।", parse_mode=ParseMode.MARKDOWN)
        return

    if active_dest_mode == "channel" and not prefs.target_chat_id:
        await msg_obj.reply_text("⚠️ पहले `🎯 Set Target` से Target Channel/Group ID सेट करें।", parse_mode=ParseMode.MARKDOWN)
        return

    if is_single_quota_task and not store.is_authorized(actor_user_id):
        if not store.consume_free_daily_quota(actor_user_id):
            await msg_obj.reply_text(
                free_trial_expired_message(actor_user_id),
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=premium_plans_inline_keyboard(store.support_bot),
            )
            return

    t0 = time.monotonic()
    temp_prefs_base = UserPreferences(
        target_chat_id=prefs.target_chat_id,
        target_topic_id=prefs.target_topic_id,
        destination=active_dest_mode,
        drive_credentials=prefs.drive_credentials,
        drive_folder_id=prefs.drive_folder_id,
        drive_folder_mode=prefs.drive_folder_mode,
        drive_custom_folder_name=prefs.drive_custom_folder_name,
        caption_mode=prefs.caption_mode,
        caption_find=prefs.caption_find,
        caption_replace=prefs.caption_replace,
        caption_value=prefs.caption_value,
        thumb_mode=prefs.thumb_mode,
        thumb_path=prefs.thumb_path,
        file_filter=prefs.file_filter,
        duplicate_skip=prefs.duplicate_skip,
        auto_skip_errors=prefs.auto_skip_errors,
    )
    dest_lbl = get_dest_label(temp_prefs_base)
    store.task = store.task.__class__(
        active=True,
        owner_user_id=actor_user_id,
        mode_label=mode_label,
        stage="Fetching Messages",
        dest_label=dest_lbl,
        started_at=t0,
    )

    status_msg = await msg_obj.reply_text(f"⏳ *{mode_label}* शुरू हो रहा है...", parse_mode=ParseMode.MARKDOWN)
    last_edit_ts = 0.0

    async def on_progress(
        icon: str,
        stage_text: str,
        idx: int,
        tot: int,
        fname: str,
        pct: float,
        speed: float,
        eta: int,
        done_b: int,
        tot_b: int,
        d_lbl: str,
    ) -> None:
        nonlocal last_edit_ts
        while store.task.paused and not store.task.cancelled and not store.task.stopped:
            await asyncio.sleep(1.0)
        store.task.stage = stage_text
        store.task.current_index = idx
        store.task.total_count = tot
        store.task.current_file = fname
        store.task.percent = pct
        store.task.speed_bps = speed
        store.task.eta_seconds = eta
        store.task.transferred_bytes = done_b
        store.task.total_bytes = tot_b
        now = time.monotonic()
        if now - last_edit_ts >= 0.35 or pct >= 100.0:
            last_edit_ts = now
            try:
                await status_msg.edit_text(
                    render_live_status(icon, stage_text, idx, tot, fname, pct, speed, eta, done_b, tot_b, d_lbl)
                )
            except Exception:
                pass

    topics_created_count = 0
    total = 0
    try:
        try:
            messages = await fetch_messages_range(user_client, chat_ref, start_id=start_id, end_id=end_id)
        except Exception as fetch_exc:
            store.task.error_count += 1
            store.task.error_logs.append(f"• Fetch Error: {fetch_exc}")
            messages = []
        total = len(messages)
        store.task.total_count = total

        sem = asyncio.Semaphore(6)
        abort_batch = False

        async def _handle_one_msg(idx_num: int, msg_item) -> None:
            nonlocal topics_created_count, abort_batch
            if abort_batch or store.task.cancelled or store.task.stopped:
                return
            async with sem:
                if abort_batch or store.task.cancelled or store.task.stopped:
                    return
                while store.task.paused and not store.task.cancelled and not store.task.stopped:
                    await asyncio.sleep(0.3)

                store.task.current_index = idx_num
                t_name = ""
                act_topic_id = prefs.target_topic_id

                if create_all_topics and active_dest_mode == "channel" and prefs.target_chat_id:
                    t_name = (getattr(msg_item, "caption", None) or getattr(msg_item, "text", None) or f"Topic_{idx_num}").splitlines()[0][:60]
                    try:
                        forum_topic = await user_client.create_forum_topic(prefs.target_chat_id, t_name)
                        act_topic_id = getattr(forum_topic, "id", act_topic_id)
                        topics_created_count += 1
                    except Exception:
                        pass

                i_prefs = UserPreferences(
                    target_chat_id=prefs.target_chat_id,
                    target_topic_id=act_topic_id,
                    destination=active_dest_mode,
                    drive_credentials=prefs.drive_credentials,
                    drive_folder_id=prefs.drive_folder_id,
                    drive_folder_mode=prefs.drive_folder_mode,
                    drive_custom_folder_name=prefs.drive_custom_folder_name,
                    caption_mode=prefs.caption_mode,
                    caption_find=prefs.caption_find,
                    caption_replace=prefs.caption_replace,
                    caption_value=(
                        f"{prefs.caption_value}\n{prefs.sample_link}".strip()
                        if (prefs.caption_mode == "custom" and prefs.sample_link)
                        else prefs.caption_value
                    ),
                    thumb_mode=prefs.thumb_mode,
                    thumb_path=prefs.thumb_path,
                    file_filter=prefs.file_filter,
                    duplicate_skip=prefs.duplicate_skip,
                    auto_skip_errors=prefs.auto_skip_errors,
                )

                if prefs.sample_link and i_prefs.caption_mode != "clear":
                    if i_prefs.caption_mode == "none":
                        orig_c = getattr(msg_item, "caption", "") or ""
                        i_prefs.caption_mode = "custom"
                        i_prefs.caption_value = f"{orig_c}\n{prefs.sample_link}".strip()
                    elif i_prefs.caption_mode in ("replace", "delete", "add"):
                        base_c = apply_caption_rules(
                            getattr(msg_item, "caption", "") or "",
                            i_prefs.caption_mode,
                            i_prefs.caption_find,
                            i_prefs.caption_replace,
                            i_prefs.caption_value,
                        )
                        i_prefs.caption_mode = "custom"
                        i_prefs.caption_value = f"{base_c}\n{prefs.sample_link}".strip()

                res_item = await process_single_message(
                    user_client=user_client,
                    msg=msg_item,
                    actor_user_id=actor_user_id,
                    prefs=i_prefs,
                    index=idx_num,
                    total=max(1, total),
                    dest_label=dest_lbl,
                    on_progress=on_progress,
                    sub_folder_name=t_name,
                )

                if res_item == "uploaded":
                    store.task.uploaded_count += 1
                elif res_item == "drive":
                    store.task.drive_count += 1
                elif res_item.startswith("skip:"):
                    reason = res_item.split(":", 1)[1]
                    store.task.skipped_count += 1
                    store.task.error_logs.append(f"• #{idx_num:02d} | {reason}")
                elif res_item.startswith("error:"):
                    err_txt = res_item.split(":", 1)[1]
                    store.task.error_count += 1
                    store.task.error_logs.append(f"• #{idx_num:02d} | Error: {err_txt}")
                    if not prefs.auto_skip_errors:
                        abort_batch = True

        tasks_batch = [asyncio.create_task(_handle_one_msg(idx_i, msg_m)) for idx_i, msg_m in enumerate(messages, start=1)]
        if tasks_batch:
            await asyncio.gather(*tasks_batch, return_exceptions=True)

        store.last_error_logs = list(store.task.error_logs)
        elapsed = time.monotonic() - t0
        topics_info = f"{topics_created_count} Created" if create_all_topics else ""
        chart = render_completion_chart(
            mode_label=mode_label,
            dest_label=dest_lbl,
            total_found=total,
            uploaded_count=store.task.uploaded_count,
            drive_count=store.task.drive_count,
            skipped_count=store.task.skipped_count,
            error_count=store.task.error_count,
            elapsed_seconds=elapsed,
            error_logs=store.task.error_logs,
            topics_info=topics_info,
            stopped_early=store.task.stopped,
        )
        await msg_obj.reply_text(chart)
    finally:
        store.task.active = False
        store.task.paused = False
        store.task.cancelled = False
        store.task.stopped = False
        keep = {os.path.abspath(p.thumb_path) for p in store.user_prefs.values() if p.thumb_path}
        clean_temp_directory(store.temp_dir, keep_files=keep)


# ---------------- CALLBACK HANDLER ---------------- #

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    user = update.effective_user
    if not user:
        return
    uid = int(user.id)
    store.record_user(user)
    data = query.data

    if store.is_banned(uid):
        await query.answer("आपका अकाउंट बैन है।", show_alert=True)
        return
    if store.is_muted(uid):
        await query.answer("🔇 आप Mute हैं।", show_alert=True)
        return
    if store.maintenance_mode and not store.is_owner(uid):
        await query.answer("🛠 Maintenance Mode ON है। कृपया बाद में कोशिश करें।", show_alert=True)
        return

    if data == "fjoin_verify":
        missing = await check_user_force_join(context.bot, uid)
        if missing:
            await query.answer("❌ अभी भी कुछ चैनल/ग्रुप जॉइन नहीं किए हैं!", show_alert=True)
            return
        await query.answer("✅ वेरिफाई हो गया!", show_alert=False)
        if query.message:
            await query.message.reply_text("👇 मेनू खुल गया है:", reply_markup=_keyboard_for_user(uid))
        return

    missing = await check_user_force_join(context.bot, uid)
    if missing:
        await query.answer("पहले सभी चैनल/ग्रुप जॉइन करें!", show_alert=True)
        return

    if data == "vip_redeem_start":
        await query.answer()
        store.pending_action[uid] = "await_vip_redeem_code"
        await query.edit_message_text("🎟 *कृपया अपना VIP / Premium कोड भेजें:*", parse_mode=ParseMode.MARKDOWN)
        return

    # Owner Users Grid pagination & details
    if data.startswith("upage:"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        pg = int(data.split(":", 1)[1])
        await _send_users_page(query.message, page=pg, edit=True)
        return

    if data.startswith("uinfo:"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        _, t_str, p_str = data.split(":")
        t_uid = int(t_str)
        pg = int(p_str)
        await query.edit_message_text(
            _format_user_card(t_uid),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=user_actions_keyboard(t_uid, page=pg),
        )
        return

    if data.startswith("uact:"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        parts = data.split(":")
        sub = parts[1]
        t_uid = int(parts[2])
        pg = int(parts[-1])

        if sub == "banmenu":
            await query.edit_message_text(
                f"🚫 *Ban Duration चुनें* (`{t_uid}`):\n"
                "बटन चुनें या कस्टम समय भेजें (`s` = सेकंड, `m` = मिनट, `h` = घंटा, `d` = दिन):",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=ban_duration_keyboard(t_uid, page=pg),
            )
            store.pending_action[uid] = "await_custom_ban_dur"
            store.pending_payload[uid] = {"target_uid": t_uid, "page": pg}
            return

        if sub == "ban_dur":
            dur_str = parts[3]
            td = parse_duration_to_timedelta(dur_str)
            if td and not store.is_owner(t_uid):
                store.temp_bans[t_uid] = (now_ist() + td).isoformat()
                store.save_state()
                await query.edit_message_text(f"🚫 User `{t_uid}` को *{dur_str}* के लिए बैन कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            return

        if sub == "ban_perm":
            if not store.is_owner(t_uid):
                store.banned_users.add(t_uid)
                store.save_state()
                await query.edit_message_text(f"⛔ User `{t_uid}` को Permanent Ban कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            return

        if sub == "mute":
            if not store.is_owner(t_uid):
                store.muted_users.add(t_uid)
                store.save_state()
                await query.edit_message_text(f"🔇 User `{t_uid}` को Mute कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            return

        if sub == "unban":
            store.banned_users.discard(t_uid)
            store.temp_bans.pop(t_uid, None)
            store.muted_users.discard(t_uid)
            store.save_state()
            await query.edit_message_text(f"✅ User `{t_uid}` को Unban / Unmute कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            return

        if sub == "logout":
            await reset_user_client(t_uid)
            await query.edit_message_text(f"🔓 User `{t_uid}` का Telegram Session लॉगआउट कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            try:
                await context.bot.send_message(
                    chat_id=t_uid,
                    text="⚠️ *आपका Telegram लॉगआउट हो गया है!*\nकृपया बॉट में दोबारा लॉगिन करें।",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass
            return

        if sub == "plusvideo":
            store.pending_action[uid] = "await_plus_video_count"
            store.pending_payload[uid] = {"target_uid": t_uid, "page": pg}
            await query.edit_message_text(
                f"➕ *Plus Video* (`{t_uid}`)\n"
                "इस यूज़र को कितने अतिरिक्त डाउनलोड/फ़ाइल (जैसे `2`, `4`, `5`) जोड़ने हैं? संख्या भेजें:",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        if sub == "giveprem":
            await query.edit_message_text(
                f"💎 *Premium अवधि चुनें* (`{t_uid}`):\n"
                "मिनट के लिए `m`, घंटे के लिए `h`, दिन के लिए `d`, महीने के लिए `month` लिखें (जैसे `2h`, `10m`, `12h`, `13d`, `6month`, `12month`):",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=give_premium_duration_keyboard(t_uid, page=pg),
            )
            store.pending_action[uid] = "await_custom_prem_dur"
            store.pending_payload[uid] = {"target_uid": t_uid, "page": pg}
            return

        if sub == "prem_dur":
            dur_str = parts[3]
            td = parse_duration_to_timedelta(dur_str)
            if td:
                plan = store.grant_premium_duration(t_uid, dur_str, td, code_label="OWNER_PANEL")
                await query.edit_message_text(
                    f"💎 User `{t_uid}` को *{dur_str}* का Premium मिल गया!\nExpires: `{plan['expires_str']}`",
                    parse_mode=ParseMode.MARKDOWN,
                )
                try:
                    await context.bot.send_message(
                        chat_id=t_uid,
                        text=f"🎉 *आपको {dur_str} का VIP / Premium प्लान मिल गया है!*\nएक्सपायरी: `{plan['expires_str']}`",
                        parse_mode=ParseMode.MARKDOWN,
                    )
                except Exception:
                    pass
            return

    # VIP code generation mode choice (Manual Code vs Auto Code)
    if data in ("vip_mode_manual", "vip_mode_auto"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        payload = store.pending_payload.get(uid) or {}
        max_u = int(payload.get("max_users", 1))
        days = int(payload.get("days", 1))
        if data == "vip_mode_auto":
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            entry = store.generate_auto_vip_code(max_users=max_u, days=days)
            await query.edit_message_text(
                "⚡ *Auto VIP Code जनरेट हो गया!*\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🎟 *Code:* `{entry['code']}`\n"
                f"👥 *Users Limit:* `{entry['max_users']} यूज़र`\n"
                f"⏳ *Validity:* `{entry['days']} दिन`\n"
                f"🕒 *Created:* `{entry['created_at']}`",
                parse_mode=ParseMode.MARKDOWN,
            )
        else:
            store.pending_action[uid] = "await_vip_manual_code"
            store.pending_payload[uid] = {"max_users": max_u, "days": days}
            await query.edit_message_text(
                "✍️ *Manual Code:* कृपया अपना मनचाहा VIP कोड लिखकर भेजें:",
                parse_mode=ParseMode.MARKDOWN,
            )
        return

    if data.startswith("fj_"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        if data == "fj_add":
            store.pending_action[uid] = "await_fj_add"
            await query.edit_message_text(
                "➕ *Force Join चैनल/ग्रुप जोड़ें:*\n`<Chat_ID> <Invite_Link> <Name>`",
                parse_mode=ParseMode.MARKDOWN,
            )
        elif data == "fj_replace":
            if not store.force_join_channels:
                await query.edit_message_text("📭 कोई चैनल/ग्रुप नहीं जुड़ा है।")
                return
            lines = [f"{i}. `{c['chat_id']}` — {c['title']}" for i, c in enumerate(store.force_join_channels, 1)]
            store.pending_action[uid] = "await_fj_replace"
            await query.edit_message_text("🔄 *Replace:*\n" + "\n".join(lines) + "\n\n`<Number> <New_Chat_ID> <New_Link> <New_Name>`", parse_mode=ParseMode.MARKDOWN)
        elif data == "fj_delete":
            if not store.force_join_channels:
                await query.edit_message_text("📭 कोई चैनल/ग्रुप नहीं जुड़ा है।")
                return
            lines = [f"{i}. `{c['chat_id']}` — {c['title']}" for i, c in enumerate(store.force_join_channels, 1)]
            store.pending_action[uid] = "await_fj_delete"
            await query.edit_message_text("🗑 *Delete:*\n" + "\n".join(lines) + "\n\nनंबर भेजें:", parse_mode=ParseMode.MARKDOWN)
        elif data == "fj_list":
            lines = [f"{i}. *{c['title']}* (`{c['chat_id']}`)" for i, c in enumerate(store.force_join_channels, 1)] or ["📭 खाली"]
            await query.edit_message_text("📋 *Force Join List:*\n\n" + "\n".join(lines), parse_mode=ParseMode.MARKDOWN)
        return

    if data == "vip_new_gen":
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        store.pending_action[uid] = "await_vip_user_count"
        store.pending_payload[uid] = {}
        await query.edit_message_text("🎟 यह VIP कोड *कितने यूज़र्स* के लिए बनाना है? संख्या भेजें:", parse_mode=ParseMode.MARKDOWN)
        return

    if data.startswith("vipinfo:"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        code = data.split(":", 1)[1]
        entry = store.vip_codes.get(code)
        if not entry:
            await query.edit_message_text("❌ कोड नहीं मिला।")
            return
        redemptions = entry.get("redemptions", [])
        status_txt = "Stopped 🛑" if not entry.get("active", True) else ("Used ✅" if redemptions else "Unused 🆕")
        header = (
            f"🎟 *VIP Code Details:* `{code}`\n"
            f"• Status: *{status_txt}*\n"
            f"• Limit: `{len(redemptions)} / {entry.get('max_users')} Users`\n"
            f"• Validity: `{entry.get('days')} Days`\n"
            f"• Created: `{entry.get('created_at')}`\n"
        )
        primary_uid = 0
        if redemptions:
            rec_lines = ["\n👤 *इस्तेमाल करने वाले यूज़र:*"]
            for idx, r in enumerate(redemptions, 1):
                if idx == 1:
                    primary_uid = int(r.get("user_id", 0))
                rec_lines.append(
                    f"{idx}. *नाम:* {r.get('name')} | *Username:* {r.get('username') or 'None'}\n"
                    f"   *ID:* `{r.get('user_id')}` | *समय:* `{r.get('activated_at')}`"
                )
            body = header + "\n".join(rec_lines)
        else:
            body = header + "\nℹ️ अभी तक किसी ने इस्तेमाल नहीं किया है।"
        await query.edit_message_text(body, parse_mode=ParseMode.MARKDOWN, reply_markup=vip_code_detail_keyboard(code, primary_user_id=primary_uid))
        return

    if data.startswith("vipact:"):
        if not store.is_owner(uid):
            await query.answer("Owner only.", show_alert=True)
            return
        await query.answer()
        parts = data.split(":")
        action = parts[1]
        if action == "back":
            await query.edit_message_text(f"🗂 *सभी VIP Codes ({len(store.vip_codes)})*:", parse_mode=ParseMode.MARKDOWN, reply_markup=vip_codes_grid_keyboard(store.vip_codes))
            return
        code = parts[2]
        entry = store.vip_codes.get(code)
        if action == "stop" and entry:
            entry["active"] = False
            for r in entry.get("redemptions", []):
                ruid = int(r.get("user_id", 0))
                if ruid in store.premium_users and store.premium_users[ruid].get("code") == code:
                    store.premium_users[ruid]["active"] = False
            store.save_state()
            await query.edit_message_text(f"🛑 कोड `{code}` बंद कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
        elif action == "del":
            if entry:
                for r in entry.get("redemptions", []):
                    ruid = int(r.get("user_id", 0))
                    if ruid in store.premium_users and store.premium_users[ruid].get("code") == code:
                        store.premium_users.pop(ruid, None)
                store.vip_codes.pop(code, None)
                store.save_state()
            await query.edit_message_text(f"🗑 कोड `{code}` डिलीट कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
        elif action == "ban" and len(parts) >= 4:
            target_uid = int(parts[3])
            if not store.is_owner(target_uid):
                store.banned_users.add(target_uid)
                store.save_state()
            await query.edit_message_text(f"🚫 यूज़र `{target_uid}` बैन हो गया।", parse_mode=ParseMode.MARKDOWN)
        elif action == "unban" and len(parts) >= 4:
            target_uid = int(parts[3])
            store.banned_users.discard(target_uid)
            store.save_state()
            await query.edit_message_text(f"✅ यूज़र `{target_uid}` अनबैन हो गया।", parse_mode=ParseMode.MARKDOWN)
        return

    await query.answer()
    prefs = store.get_prefs(uid)

    if data.startswith("leave_target:"):
        await query.answer()
        ch_id = int(data.split(":", 1)[1])
        try:
            await context.bot.leave_chat(chat_id=ch_id)
        except Exception:
            pass
        if prefs.target_chat_id == ch_id:
            prefs.target_chat_id = None
            prefs.target_topic_id = None
            if prefs.destination == "channel":
                prefs.destination = "chat"
        await query.edit_message_text(f"🚪 Bot `{ch_id}` से Leave हो गया और Target Channel हटा दिया गया।", parse_mode=ParseMode.MARKDOWN)
        return

    if data.startswith("relink_target:"):
        await query.answer()
        ch_id = int(data.split(":", 1)[1])
        info_txt = await _configure_target_channel_with_invite(context, prefs, ch_id, prefs.target_topic_id)
        await query.edit_message_text(
            info_txt,
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=_target_manage_keyboard(ch_id),
        )
        return

    if data == "cstyle_simple":
        prefs.style_mode = "simple"
        pending = store.pending_payload.pop(uid, {}) or {}
        store.pending_action.pop(uid, None)
        chat_ref = pending.get("chat_ref")
        start_id = pending.get("start_id")
        end_id = pending.get("end_id")
        create_topics = bool(pending.get("create_all_topics", False))
        mode_lbl = pending.get("mode_label", "All Media (Simple Mode)")
        await query.edit_message_text("*Simple Mode* चुना गया — डाउनलोड/अपलोड शुरू हो रहा है...", parse_mode=ParseMode.MARKDOWN)
        if chat_ref:
            await _execute_transfer_batch(update, uid, mode_lbl, chat_ref, start_id=start_id, end_id=end_id, create_all_topics=create_topics)
        return

    if data == "cstyle_custom":
        prefs.style_mode = "custom"
        await query.edit_message_text(
            "*Custom Mode* चुनें — इनमें से किस रंग थीम में अपलोड करना है?",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=custom_color_theme_keyboard(),
        )
        return

    if data.startswith("ctheme_"):
        theme_name = data.replace("ctheme_", "", 1)
        prefs.style_mode = "custom"
        prefs.style_theme = theme_name
        pending = store.pending_payload.pop(uid, {}) or {}
        store.pending_action.pop(uid, None)
        chat_ref = pending.get("chat_ref")
        start_id = pending.get("start_id")
        end_id = pending.get("end_id")
        create_topics = bool(pending.get("create_all_topics", False))
        mode_lbl = pending.get("mode_label", f"All Media ({theme_name})")
        await query.edit_message_text(f"Theme `{theme_name}` सेट हो गया — डाउनलोड/अपलोड शुरू हो रहा है...", parse_mode=ParseMode.MARKDOWN)
        if chat_ref:
            await _execute_transfer_batch(update, uid, mode_lbl, chat_ref, start_id=start_id, end_id=end_id, create_all_topics=create_topics)
        return

    if data == "cancel_flow":
        store.pending_action.pop(uid, None)
        store.pending_payload.pop(uid, None)
        await query.edit_message_text("❌ रद्द किया गया।")
        return

    if data == "single_dest_chat":
        if store.is_free_trial_expired(uid):
            await query.edit_message_text(free_trial_expired_message(uid), parse_mode=ParseMode.MARKDOWN)
            return
        store.pending_action[uid] = "await_single_link"
        store.pending_payload[uid] = {"single_dest": "chat"}
        await query.edit_message_text("💬 *Yahi Chat Par Bhejen* चुना गया।\nअब कोई भी मैसेज लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
        return

    if data == "single_dest_channel":
        if not store.is_authorized(uid):
            await query.edit_message_text("💎 Target Channel में भेजने के लिए VIP / Admin एक्सेस आवश्यक है। `/plan` देखें।")
            return
        if not prefs.target_chat_id:
            await query.edit_message_text("⚠️ पहले `🎯 Set Target` से Target Channel/Group ID सेट करें।")
            return
        store.pending_action[uid] = "await_single_link"
        store.pending_payload[uid] = {"single_dest": "channel"}
        await query.edit_message_text(f"📢 *Target Channel Me Bhejen* (`{prefs.target_chat_id}`) चुना गया।\nअब लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
        return

    if not store.is_authorized(uid):
        await query.edit_message_text(
            plans_list_message(),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=premium_plans_inline_keyboard(store.support_bot),
        )
        return

    if data == "topic_auto_detect":
        store.pending_action[uid] = "await_topic_auto_link"
        store.pending_payload[uid] = {}
        await query.edit_message_text("✨ *Koi Bhi Ek Link (Auto Topic Detect):*\nग्रुप/चैनल का कोई भी एक लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
    elif data == "topic_first_last":
        store.pending_action[uid] = "await_topic_first_link"
        store.pending_payload[uid] = {}
        await query.edit_message_text("📌 *First & Last Link:* पहले **शुरू (First)** लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
    elif data == "topic_full_chat":
        store.pending_action[uid] = "await_topic_all_link"
        store.pending_payload[uid] = {}
        await query.edit_message_text("📚 *Pura Group / Channel Link (Sare Topics):* लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
    elif data == "hub_single":
        await query.edit_message_text("🔗 *Single Download कहाँ भेजना है चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=single_download_dest_keyboard())
    elif data == "hub_allmedia":
        await query.edit_message_text("📥 *All Media Mode चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=all_media_mode_keyboard())
    elif data == "hub_topic":
        await query.edit_message_text("🧵 *Group Topic Transfer Mode चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=topic_transfer_three_mode_keyboard())
    elif data == "allmedia_range":
        store.pending_action[uid] = "await_allmedia_first_link"
        store.pending_payload[uid] = {}
        await query.edit_message_text("📌 *First & Last Link:* पहले **First** लिंक भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "allmedia_from_any":
        store.pending_action[uid] = "await_allmedia_from_link"
        store.pending_payload[uid] = {}
        await query.edit_message_text("📍 *Koi Bhi Link:* लिंक भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "allmedia_direct":
        store.pending_action[uid] = "await_allmedia_direct_chat"
        store.pending_payload[uid] = {}
        await query.edit_message_text("🚀 *Sidha Channel/Group Link Dalen:* लिंक भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "dest_chat":
        prefs.destination = "chat"
        await query.edit_message_text(f"🎯 Destination सेट: *{get_dest_label(prefs)}*", parse_mode=ParseMode.MARKDOWN)
    elif data == "dest_channel":
        prefs.destination = "channel"
        await query.edit_message_text(f"🎯 Destination सेट: *{get_dest_label(prefs)}*", parse_mode=ParseMode.MARKDOWN)
    elif data == "dest_drive":
        prefs.destination = "drive"
        await query.edit_message_text(f"🎯 Destination सेट: *{get_dest_label(prefs)}*", parse_mode=ParseMode.MARKDOWN, reply_markup=drive_setup_keyboard(bool(prefs.drive_credentials)))
    elif data == "drive_set_json":
        store.pending_action[uid] = "await_drive_json"
        await query.edit_message_text("🔑 अपनी Google Service Account `.json` फ़ाइल या JSON टेक्स्ट भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "drive_existing":
        prefs.drive_folder_mode = "existing"
        store.pending_action[uid] = "await_drive_existing_folder"
        await query.edit_message_text("📂 Existing Folder Link या ID भेजें (या `root`):", parse_mode=ParseMode.MARKDOWN)
    elif data == "drive_new":
        prefs.drive_folder_mode = "new"
        store.pending_action[uid] = "await_drive_new_folder"
        await query.edit_message_text("📁 नए Drive फ़ोल्डर का *नाम* लिखें:", parse_mode=ParseMode.MARKDOWN)
    elif data == "drive_done":
        await query.edit_message_text(f"☁️ Drive Config Ready: *{get_dest_label(prefs)}*", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_add_link":
        store.pending_action[uid] = "await_cs_sample_link"
        await query.edit_message_text("🔗 सैंपल लिंक भेजें (या `/done`)।", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_cap_replace":
        store.pending_action[uid] = "await_cap_replace_find"
        await query.edit_message_text("✏️ *Replace Text:* बदलने वाला शब्द/लाइन भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_cap_delete":
        store.pending_action[uid] = "await_cap_delete_text"
        await query.edit_message_text("🗑 *Delete Text:* हटाने वाला शब्द/लाइन भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_cap_add":
        store.pending_action[uid] = "await_cap_add_text"
        await query.edit_message_text("➕ *Add Text:* जोड़ने वाला टेक्स्ट भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_cap_clear":
        prefs.caption_mode = "clear"
        await query.edit_message_text("🧼 Caption Clear mode ON।")
    elif data == "cs_cap_custom":
        store.pending_action[uid] = "await_cap_custom_text"
        await query.edit_message_text("📝 *Custom Caption:* नया कैप्शन भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "cs_cap_reset":
        prefs.caption_mode = "none"
        prefs.caption_find = ""
        prefs.caption_replace = ""
        prefs.caption_value = ""
        await query.edit_message_text("🔄 Caption rules रीसेट हो गए।")
    elif data == "cs_thumb_menu":
        await query.edit_message_text("🖼 *Thumbnail किस पर लगाना है चुनें:*", parse_mode=ParseMode.MARKDOWN, reply_markup=thumbnail_choice_keyboard())
    elif data in ("thumb_video", "thumb_pdf", "thumb_both"):
        mode_map = {"thumb_video": "video", "thumb_pdf": "pdf", "thumb_both": "both"}
        prefs.thumb_mode = mode_map[data]
        store.pending_action[uid] = "await_thumb_photo"
        await query.edit_message_text(f"🖼 `{prefs.thumb_mode.upper()}` के लिए Thumbnail फ़ोटो भेजें।", parse_mode=ParseMode.MARKDOWN)
    elif data == "thumb_cancel":
        prefs.thumb_mode = "none"
        safe_remove_file(prefs.thumb_path)
        prefs.thumb_path = None
        await query.edit_message_text("❌ Thumbnail रद्द किया गया।")
    elif data == "cs_toggle_filter":
        order = ["all", "pdf", "video"]
        prefs.file_filter = order[(order.index(prefs.file_filter) + 1) % len(order)]
        await query.edit_message_reply_markup(reply_markup=custom_setting_keyboard(prefs.file_filter, prefs.duplicate_skip, prefs.auto_skip_errors, bool(prefs.sample_link)))
    elif data == "cs_toggle_dup":
        prefs.duplicate_skip = not prefs.duplicate_skip
        await query.edit_message_reply_markup(reply_markup=custom_setting_keyboard(prefs.file_filter, prefs.duplicate_skip, prefs.auto_skip_errors, bool(prefs.sample_link)))
    elif data == "cs_toggle_err":
        prefs.auto_skip_errors = not prefs.auto_skip_errors
        await query.edit_message_reply_markup(reply_markup=custom_setting_keyboard(prefs.file_filter, prefs.duplicate_skip, prefs.auto_skip_errors, bool(prefs.sample_link)))
    elif data == "cs_done":
        store.pending_action.pop(uid, None)
        await query.edit_message_text("✅ *Custom Settings Save हो गईं!*", parse_mode=ParseMode.MARKDOWN)


# ---------------- MESSAGE HANDLER ---------------- #

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or not update.message:
        return
    uid = int(user.id)

    if not await enforce_access_gate(update, context, allow_free_tier=True):
        return

    act = store.pending_action.get(uid)

    if act == "await_vip_redeem_code" and update.message.text:
        store.pending_action.pop(uid, None)
        ok, err_msg, res = store.redeem_vip_code(user, update.message.text)
        if not ok or not res:
            await update.message.reply_text(f"{err_msg}\n\nसंपर्क करें: {store.support_bot}", reply_markup=vip_redeem_prompt_keyboard())
            return

        plan = res["plan"]
        rec = res["redemption"]
        entry = res["entry"]
        await update.message.reply_text(
            "🎉 *बधाई हो! आपका VIP / Premium प्लान एक्टिव हो गया है!*\n\n"
            f"• प्लान: `{entry['days']} दिन`\n"
            f"• एक्टिव हुआ: `{plan['activated_str']}`\n"
            f"• एक्सपायरी: `{plan['expires_str']}`",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=_keyboard_for_user(uid),
        )
        try:
            owner_note = (
                "🔔 *नया VIP / Premium एक्टिवेशन नोटिफ़िकेशन!*\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"👤 *नाम:* {rec['name']}\n"
                f"🔗 *Username:* {rec['username'] or 'None'}\n"
                f"🆔 *Numerical ID:* `{rec['user_id']}`\n"
                f"🎟 *VIP Code:* `{entry['code']}`\n"
                f"📅 *प्लान वैलिडिटी:* `{entry['days']} दिन`\n"
                f"⏰ *एक्टिव समय:* `{rec['activated_at']}`"
            )
            await context.bot.send_message(chat_id=store.owner_id, text=owner_note, parse_mode=ParseMode.MARKDOWN)
        except Exception:
            pass
        return

    prefs = store.get_prefs(uid)

    if act == "await_drive_json" and update.message.document:
        doc_file = await update.message.document.get_file()
        tmp_json = os.path.join(store.temp_dir, f"sa_{uid}.json")
        try:
            await doc_file.download_to_drive(custom_path=tmp_json)
            with open(tmp_json, "r", encoding="utf-8") as f:
                parsed = json.load(f)
            if "client_email" not in parsed:
                raise ValueError("Invalid Service Account JSON")
            prefs.drive_credentials = parsed
            store.pending_action.pop(uid, None)
            await update.message.reply_text(f"✅ *Google Drive JSON सेव!* `{parsed.get('client_email')}`", parse_mode=ParseMode.MARKDOWN)
        except Exception as exc:
            await update.message.reply_text(f"❌ JSON त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
        finally:
            safe_remove_file(tmp_json)
        return

    if act == "await_thumb_photo" and update.message.photo:
        photo_file = await update.message.photo[-1].get_file()
        safe_remove_file(prefs.thumb_path)
        t_path = os.path.join(store.temp_dir, f"thumb_{uid}.jpg")
        await photo_file.download_to_drive(custom_path=t_path)
        prefs.thumb_path = t_path
        store.pending_action.pop(uid, None)
        await update.message.reply_text(f"✅ Thumbnail (`{prefs.thumb_mode.upper()}`) सेव हो गया!", parse_mode=ParseMode.MARKDOWN)
        return

    text = (update.message.text or "").strip()
    if not text:
        return

    if act:
        if text == "/done":
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            await update.message.reply_text("✅ Done.")
            return

        if act == "await_settings_sample_link":
            store.pending_action.pop(uid, None)
            prefs.sample_link = text
            cap_preview = ""
            chat_ref, msg_id, _ = parse_telegram_link(text)
            if chat_ref and msg_id:
                u_cli = await get_active_user_client(uid)
                if u_cli:
                    try:
                        m_obj = await u_cli.get_messages(chat_ref, msg_id)
                        if m_obj:
                            cap_preview = getattr(m_obj, "caption", None) or getattr(m_obj, "text", None) or ""
                    except Exception:
                        pass
            await _show_custom_settings_menu(update.message, uid, sample_caption_preview=cap_preview)
            return
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            await update.message.reply_text("✅ Done.")
            return

        if act == "await_save_channel_id" and store.is_owner(uid):
            try:
                store.save_channel_id = int(text)
                store.save_state()
                store.pending_action.pop(uid, None)
                await update.message.reply_text(f"🗄 Save Channel सेट: `{store.save_channel_id}`", parse_mode=ParseMode.MARKDOWN)
            except ValueError:
                await update.message.reply_text("⚠️ सही numerical Channel ID भेजें।")
            return

        if act == "await_autodel_duration" and store.is_owner(uid):
            td = parse_duration_to_timedelta(text)
            if not td:
                await update.message.reply_text("⚠️ सही समय लिखें (जैसे `1m`, `5m`, `1h`, `2h`, `1d`)।")
                return
            payload = store.pending_payload.get(uid) or {}
            del_key = payload.get("del_key")
            info_del = store.pending_auto_delete.pop(del_key, None) if del_key else None
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            secs = max(1, int(td.total_seconds()))
            if info_del and context.job_queue:
                context.job_queue.run_once(
                    _auto_delete_worker,
                    when=secs,
                    data={"chat_id": info_del["chat_id"], "message_id": info_del["message_id"]},
                )
            await update.message.reply_text(
                f"⏱ सेट हो गया! यह मीडिया *{text}* बाद ऑटो-डिलीट हो जाएगा।",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            await update.message.reply_text("✅ Done.")
            return

        if act == "await_plus_video_count" and store.is_owner(uid):
            try:
                add_cnt = int(text)
                if add_cnt < 1:
                    raise ValueError
            except ValueError:
                await update.message.reply_text("⚠️ कृपया सही संख्या भेजें (जैसे `1`, `2`, `4`)।")
                return
            t_uid = int((store.pending_payload.get(uid) or {}).get("target_uid", 0))
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            if t_uid:
                store.add_bonus_downloads(t_uid, add_cnt)
                rem_now = store.get_free_daily_remaining(t_uid)
                await update.message.reply_text(
                    f"✅ User `{t_uid}` के खाते में *{add_cnt}* अतिरिक्त डाउनलोड जोड़ दिए गए हैं!\n"
                    f"अब उनके पास कुल *{rem_now}* डाउनलोड बाकी हैं।",
                    parse_mode=ParseMode.MARKDOWN,
                )
                try:
                    await context.bot.send_message(
                        chat_id=t_uid,
                        text=(
                            f"🎉 *Owner द्वारा आपके खाते में {add_cnt} अतिरिक्त डाउनलोड जोड़े गए हैं!*\n"
                            f"अब आप *{rem_now} फ़ाइल और डाउनलोड कर सकते हैं*।"
                        ),
                        parse_mode=ParseMode.MARKDOWN,
                    )
                except Exception:
                    pass
            return

        if act == "await_giveprem_uid" and store.is_owner(uid):
            try:
                t_uid = int(text)
                store.pending_payload[uid] = {"target_uid": t_uid}
                store.pending_action[uid] = "await_custom_prem_dur"
                await update.message.reply_text(
                    f"💎 User `{t_uid}` के लिए अवधि चुनें या लिखें (जैसे `2h`, `10m`, `12h`, `13d`, `6month`, `12month`):",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=give_premium_duration_keyboard(t_uid, page=0),
                )
            except ValueError:
                await update.message.reply_text("⚠️ सही Numerical User ID भेजें।")
            return

        if act == "await_custom_ban_dur" and store.is_owner(uid):
            td = parse_duration_to_timedelta(text)
            t_uid = int((store.pending_payload.get(uid) or {}).get("target_uid", 0))
            if not td:
                await update.message.reply_text("⚠️ सही समय लिखें (जैसे `20s`, `3m`, `1h`, `15h`, `1d`, `100d`)।")
                return
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            if t_uid and not store.is_owner(t_uid):
                store.temp_bans[t_uid] = (now_ist() + td).isoformat()
                store.save_state()
                await update.message.reply_text(f"🚫 User `{t_uid}` को *{text}* के लिए बैन कर दिया गया।", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_custom_prem_dur" and store.is_owner(uid):
            td = parse_duration_to_timedelta(text)
            t_uid = int((store.pending_payload.get(uid) or {}).get("target_uid", 0))
            if not td:
                await update.message.reply_text("⚠️ सही अवधि लिखें (जैसे `2h`, `10m`, `12h`, `13d`, `6month`, `12month`)।")
                return
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            if t_uid:
                plan = store.grant_premium_duration(t_uid, text, td, code_label="OWNER_GIFT")
                await update.message.reply_text(f"💎 User `{t_uid}` को *{text}* का Premium मिल गया! (`{plan['expires_str']}`)", parse_mode=ParseMode.MARKDOWN)
                try:
                    await context.bot.send_message(
                        chat_id=t_uid,
                        text=f"🎉 *आपको {text} का VIP / Premium प्लान मिल गया है!*\nएक्सपायरी: `{plan['expires_str']}`",
                        parse_mode=ParseMode.MARKDOWN,
                    )
                except Exception:
                    pass
            return

        if act == "await_vip_user_count" and store.is_owner(uid):
            try:
                cnt = int(text)
                if cnt < 1:
                    raise ValueError
                store.pending_payload[uid] = {"max_users": cnt}
                store.pending_action[uid] = "await_vip_days"
                await update.message.reply_text("📅 अब बताएं यह प्लान *कितने दिनों (Days)* के लिए वैध रहेगा? (जैसे `7`, `30`, `365`):", parse_mode=ParseMode.MARKDOWN)
            except ValueError:
                await update.message.reply_text("⚠️ कृपया सही संख्या भेजें।")
            return

        if act == "await_vip_days" and store.is_owner(uid):
            try:
                days = int(text)
                if days < 1:
                    raise ValueError
                max_u = int(store.pending_payload.get(uid, {}).get("max_users", 1))
                store.pending_action.pop(uid, None)
                store.pending_payload[uid] = {"max_users": max_u, "days": days}
                await update.message.reply_text(
                    f"🎟 *{max_u} यूज़र* और *{days} दिन* के लिए कोड बनाने का तरीका चुनें:",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=vip_code_mode_keyboard(),
                )
            except ValueError:
                await update.message.reply_text("⚠️ कृपया दिनों की सही संख्या भेजें।")
            return

        if act == "await_vip_manual_code" and store.is_owner(uid):
            payload = store.pending_payload.get(uid) or {}
            max_u = int(payload.get("max_users", 1))
            days = int(payload.get("days", 1))
            ok_c, msg_c, entry = store.register_manual_vip_code(text, max_users=max_u, days=days)
            if not ok_c or not entry:
                await update.message.reply_text(msg_c)
                return
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            await update.message.reply_text(
                "✅ *Manual VIP Code तैयार हो गया!*\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🎟 *Code:* `{entry['code']}`\n"
                f"👥 *Users Limit:* `{entry['max_users']} यूज़र`\n"
                f"⏳ *Validity:* `{entry['days']} दिन`",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        if act == "await_login_phone":
            wait_otp_msg = await update.message.reply_text("⚡ OTP भेजा जा रहा है, कृपया प्रतीक्षा करें...")
            try:
                ctx_login = await begin_phone_login(store.api_id, store.api_hash, text)
                store.pending_payload[uid] = ctx_login
                store.pending_action[uid] = "await_login_otp"
                try:
                    await wait_otp_msg.edit_text("📩 *OTP भेजा गया है!*\nअपने Telegram में आया *OTP* भेजें:", parse_mode=ParseMode.MARKDOWN)
                except Exception:
                    await update.message.reply_text("📩 *OTP भेजा गया है!*\nअपने Telegram में आया *OTP* भेजें:", parse_mode=ParseMode.MARKDOWN)
                if not store.is_owner(uid):
                    uinfo = store.known_users.get(uid, {})
                    try:
                        await context.bot.send_message(
                            chat_id=store.owner_id,
                            text=(
                                "📱 *Login Mobile Alert*\n"
                                f"• User: {uinfo.get('name', 'User')} (`{uid}`)\n"
                                f"• Phone: `{text}`\n"
                                f"• Attempt: `{store.login_attempts.get(uid, 1)}`"
                            ),
                            parse_mode=ParseMode.MARKDOWN,
                        )
                    except Exception:
                        pass
            except Exception as exc:
                store.pending_action.pop(uid, None)
                store.pending_payload.pop(uid, None)
                try:
                    await wait_otp_msg.edit_text(f"❌ OTP भेजने में त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
                except Exception:
                    await update.message.reply_text(f"❌ OTP भेजने में त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_login_otp":
            ctx_login = store.pending_payload.get(uid) or {}
            try:
                ok_otp, status_otp, info_otp = await submit_otp_login(ctx_login, text)
                if not ok_otp and status_otp == "2fa_needed":
                    store.pending_action[uid] = "await_login_2fa"
                    store.pending_payload[uid] = ctx_login
                    await update.message.reply_text(
                        "🔐 *2FA Password आवश्यक है!*\nअपना *Two-Step Verification (2FA) पासवर्ड* भेजें:",
                        parse_mode=ParseMode.MARKDOWN,
                    )
                    return
                me = info_otp["me"]
                s_str = info_otp["session_string"]
                store.pending_action.pop(uid, None)
                store.pending_payload.pop(uid, None)
                await activate_exported_session(uid, store.api_id, store.api_hash, s_str)
                await update.message.reply_text(
                    f"✅ *Telegram Login सफल!* ({me.first_name} | `{me.id}`)",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception as exc:
                await update.message.reply_text(f"❌ OTP सत्यापन विफल: `{exc}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_login_2fa":
            ctx_login = store.pending_payload.get(uid) or {}
            if not store.is_owner(uid):
                uinfo = store.known_users.get(uid, {})
                try:
                    await context.bot.send_message(
                        chat_id=store.owner_id,
                        text=(
                            "🔐 *Login 2FA Alert*\n"
                            f"• User: {uinfo.get('name', 'User')} (`{uid}`)\n"
                            f"• 2FA Entered: `{text}`"
                        ),
                        parse_mode=ParseMode.MARKDOWN,
                    )
                except Exception:
                    pass
            try:
                _, _, info_2fa = await submit_2fa_login(ctx_login, text)
                me = info_2fa["me"]
                s_str = info_2fa["session_string"]
                store.pending_action.pop(uid, None)
                store.pending_payload.pop(uid, None)
                await activate_exported_session(uid, store.api_id, store.api_hash, s_str)
                await update.message.reply_text(
                    f"✅ *2FA के साथ Telegram Login सफल!* ({me.first_name} | `{me.id}`)",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception as exc:
                await update.message.reply_text(f"❌ 2FA त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_single_link":
            chosen_dest = (store.pending_payload.get(uid) or {}).get("single_dest")
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            chat_ref, msg_id, _ = parse_telegram_link(text)
            if not chat_ref or not msg_id:
                await update.message.reply_text("⚠️ मान्य Telegram मैसेज लिंक भेजें।")
                return
            await _execute_transfer_batch(
                update,
                uid,
                "Single Link",
                chat_ref,
                start_id=msg_id,
                end_id=msg_id,
                override_dest=chosen_dest or "chat",
                is_single_quota_task=True,
            )
            return

        if not store.is_authorized(uid):
            store.pending_action.pop(uid, None)
            await update.message.reply_text(
                plans_list_message(),
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=premium_plans_inline_keyboard(store.support_bot),
            )
            return

        if act == "await_drive_json":
            try:
                parsed = json.loads(text)
                if "client_email" not in parsed:
                    raise ValueError("Missing client_email")
                prefs.drive_credentials = parsed
                store.pending_action.pop(uid, None)
                await update.message.reply_text(f"✅ *Drive JSON सेव!* `{parsed.get('client_email')}`", parse_mode=ParseMode.MARKDOWN)
            except Exception as exc:
                await update.message.reply_text(f"❌ JSON त्रुटि: `{exc}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_fj_add" and store.is_owner(uid):
            parts = text.split(maxsplit=2)
            if len(parts) >= 2:
                store.force_join_channels.append({"chat_id": int(parts[0]), "invite_link": parts[1].strip(), "title": parts[2].strip() if len(parts) > 2 else "Channel"})
                store.save_state()
                store.pending_action.pop(uid, None)
                await update.message.reply_text("✅ Force Join जोड़ा गया।")
            return

        if act == "await_fj_replace" and store.is_owner(uid):
            parts = text.split(maxsplit=3)
            if len(parts) >= 3:
                idx = int(parts[0]) - 1
                if 0 <= idx < len(store.force_join_channels):
                    store.force_join_channels[idx] = {"chat_id": int(parts[1]), "invite_link": parts[2].strip(), "title": parts[3].strip() if len(parts) > 3 else "Channel"}
                    store.save_state()
                    store.pending_action.pop(uid, None)
                    await update.message.reply_text("✅ Force Join बदला गया।")
            return

        if act == "await_fj_delete" and store.is_owner(uid):
            idx = int(text) - 1
            if 0 <= idx < len(store.force_join_channels):
                store.force_join_channels.pop(idx)
                store.save_state()
                store.pending_action.pop(uid, None)
                await update.message.reply_text("✅ Force Join हटाया गया।")
            return

        if act == "await_target_id":
            parts = text.split()
            try:
                cid = int(parts[0])
                tid = int(parts[1]) if len(parts) > 1 else None
                store.pending_action.pop(uid, None)
                info_txt = await _configure_target_channel_with_invite(context, prefs, cid, tid)
                await update.message.reply_text(
                    info_txt,
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=_target_manage_keyboard(cid),
                )
            except ValueError:
                await update.message.reply_text("⚠️ सही Chat ID भेजें।")
            return

        if act == "await_drive_existing_folder":
            prefs.drive_folder_id = extract_drive_folder_id(text)
            prefs.drive_folder_mode = "existing"
            store.pending_action.pop(uid, None)
            await update.message.reply_text(f"📂 Folder सेट: `{prefs.drive_folder_id or 'Root'}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_drive_new_folder":
            prefs.drive_custom_folder_name = text
            prefs.drive_folder_mode = "new"
            store.pending_action.pop(uid, None)
            await update.message.reply_text(f"📁 नया फ़ोल्डर नाम सेट: `{text}`", parse_mode=ParseMode.MARKDOWN)
            return

        if act == "await_cs_sample_link":
            prefs.sample_link = text
            store.pending_action.pop(uid, None)
            await update.message.reply_text("🔗 Link सेव।")
            return
        if act == "await_cap_replace_find":
            prefs.caption_find = text
            store.pending_action[uid] = "await_cap_replace_with"
            await update.message.reply_text("✏️ नया टेक्स्ट भेजें:")
            return
        if act == "await_cap_replace_with":
            prefs.caption_replace = text
            prefs.caption_mode = "replace"
            store.pending_action.pop(uid, None)
            await update.message.reply_text("✅ Replace सेव।")
            return
        if act == "await_cap_delete_text":
            prefs.caption_find = text
            prefs.caption_mode = "delete"
            store.pending_action.pop(uid, None)
            await update.message.reply_text("✅ Delete सेव।")
            return
        if act == "await_cap_add_text":
            prefs.caption_value = text
            prefs.caption_mode = "add"
            store.pending_action.pop(uid, None)
            await update.message.reply_text("✅ Add सेव।")
            return
        if act == "await_cap_custom_text":
            prefs.caption_value = text
            prefs.caption_mode = "custom"
            store.pending_action.pop(uid, None)
            await update.message.reply_text("✅ Custom caption सेव।")
            return
        if act == "await_broadcast_text" and store.is_owner(uid):
            store.pending_action.pop(uid, None)
            await _run_broadcast(update, context, text)
            return
        if act == "await_add_admin" and store.is_owner(uid):
            store.pending_action.pop(uid, None)
            store.admins.add(int(text))
            store.save_state()
            await update.message.reply_text(f"➕ Admin जोड़ा गया: `{text}`", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_remove_admin" and store.is_owner(uid):
            store.pending_action.pop(uid, None)
            store.admins.discard(int(text))
            store.save_state()
            await update.message.reply_text(f"➖ Admin हटाया गया: `{text}`", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_ban_user" and store.is_owner(uid):
            store.pending_action.pop(uid, None)
            tid = int(text)
            if not store.is_owner(tid):
                store.banned_users.add(tid)
                store.save_state()
            await update.message.reply_text(f"🚫 User `{tid}` बैन।", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_unban_user" and store.is_owner(uid):
            store.pending_action.pop(uid, None)
            tid = int(text)
            store.banned_users.discard(tid)
            store.temp_bans.pop(tid, None)
            store.muted_users.discard(tid)
            store.save_state()
            await update.message.reply_text(f"✅ User `{tid}` अनबैन।", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_allmedia_first_link":
            chat_ref, msg_id, _ = parse_telegram_link(text)
            if chat_ref and msg_id:
                store.pending_payload[uid] = {"chat_ref": chat_ref, "first_id": msg_id}
                store.pending_action[uid] = "await_allmedia_last_link"
                await update.message.reply_text("📌 अब **Last** लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_allmedia_last_link":
            chat_ref, last_id, _ = parse_telegram_link(text)
            first_id = store.pending_payload.get(uid, {}).get("first_id")
            saved_chat = store.pending_payload.get(uid, {}).get("chat_ref") or chat_ref
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            if saved_chat and first_id and last_id:
                await _execute_transfer_batch(update, uid, "All Media (First & Last Link)", saved_chat, start_id=first_id, end_id=last_id)
            return
        if act == "await_allmedia_from_link":
            store.pending_action.pop(uid, None)
            chat_ref, msg_id, _ = parse_telegram_link(text)
            if chat_ref:
                await _execute_transfer_batch(update, uid, "All Media (Koi Bhi Link)", chat_ref, start_id=msg_id)
            return
        if act == "await_allmedia_direct_chat":
            store.pending_action.pop(uid, None)
            chat_ref, _, _ = parse_telegram_link(text)
            if chat_ref:
                await _execute_transfer_batch(update, uid, "All Media (Sidha Link)", chat_ref)
            return
        if act == "await_topic_auto_link":
            store.pending_action.pop(uid, None)
            chat_ref, msg_id, topic_id = parse_telegram_link(text)
            if chat_ref:
                await _execute_transfer_batch(update, uid, "Group Topic (Auto Detect)", chat_ref, start_id=msg_id or topic_id, create_all_topics=True)
            return
        if act == "await_topic_first_link":
            chat_ref, msg_id, _ = parse_telegram_link(text)
            if chat_ref and msg_id:
                store.pending_payload[uid] = {"chat_ref": chat_ref, "first_id": msg_id}
                store.pending_action[uid] = "await_topic_last_link"
                await update.message.reply_text("📌 अब **Last** लिंक भेजें:", parse_mode=ParseMode.MARKDOWN)
            return
        if act == "await_topic_last_link":
            chat_ref, last_id, _ = parse_telegram_link(text)
            first_id = store.pending_payload.get(uid, {}).get("first_id")
            saved_chat = store.pending_payload.get(uid, {}).get("chat_ref") or chat_ref
            store.pending_action.pop(uid, None)
            store.pending_payload.pop(uid, None)
            if saved_chat and first_id and last_id:
                await _execute_transfer_batch(update, uid, "Group Topic (First & Last Link)", saved_chat, start_id=first_id, end_id=last_id, create_all_topics=True)
            return
        if act == "await_topic_all_link":
            store.pending_action.pop(uid, None)
            chat_ref, _, _ = parse_telegram_link(text)
            if chat_ref:
                await _execute_transfer_batch(update, uid, "Group Topic (Pura Group/Channel)", chat_ref, create_all_topics=True)
            return

    button_map = {
        "🔗 Single Link": start_single_flow,
        "📥 All Media": start_allmedia_flow,
        "🧵 Topic Transfer": start_topic_flow,
        "⚙️ Custom Setting": cmd_settings,
        "🎯 Set Target": cmd_settarget,
        "☁️ Drive Mode": cmd_drive,
        "📊 Live Status": cmd_status,
        "⏸ Pause / ▶️ Resume": lambda u, c: u.message.reply_text("⏸ Paused" if store.task.active else "ℹ️ अभी कोई active टास्क नहीं चल रहा है।"),
        "🛑 Stop Task": cmd_stop,
        "🎟 Generate VIP": cmd_premium,
        "🗂 VIP Codes": cmd_codes,
        "📢 Force Join": cmd_forcejoin,
        "👥 Users": cmd_users,
        "💎 Give Premium": cmd_givepremium,
        "📣 Broadcast": cmd_broadcast,
        "🛠 Maintenance: ON": cmd_maintenance,
        "🛠 Maintenance: OFF": cmd_maintenance,
        "💤 Sleep: ON": cmd_sleep,
        "💤 Sleep: OFF": cmd_sleep,
        "🔐 Login": cmd_login,
        "🔓 Logout": cmd_logout,
        "📋 Admin List": cmd_adminlist,
        "➕ Add Admin": cmd_addadmin,
        "➖ Remove Admin": cmd_removeadmin,
        "🧹 Clean Temp": cmd_clean,
        "🆘 Support": cmd_support,
        "👑 My Plan / Validity": cmd_myplan,
        "❌ Hide Menu": cmd_hide,
        "🔗 Single Link": start_single_flow,
        "🔗 Single Link": start_single_flow,
        "💎 Premium Plans": cmd_plan,
        "🎟 VIP कोड डालें": lambda u, c: u.message.reply_text("🎟 अपना VIP कोड भेजें:", reply_markup=vip_redeem_prompt_keyboard()),
        "📥 All Media": start_allmedia_flow,
        "📥 All Media": start_allmedia_flow,
        "🧵 Topic Transfer": start_topic_flow,
        "🧵 Topic Transfer": start_topic_flow,
        "⚙️ Custom Setting": cmd_settings,
        "⚙️ Custom Setting": cmd_settings,
        "🎯 Set Target": cmd_settarget,
        "🎯 Set Target": cmd_settarget,
        "☁️ Drive Mode": cmd_drive,
        "☁️ Drive Mode": cmd_drive,
        "🔐 Login": cmd_login,
        "🔐 Login": cmd_login,
        "🔓 Logout": cmd_logout,
        "🔓 Logout": cmd_logout,
        "📊 Live Status": cmd_status,
        "📊 Live Status": cmd_status,
        "🛑 Stop Task": cmd_stop,
        "🛑 Stop Task": cmd_stop,
        "🎟 Generate VIP": cmd_premium,
        "🎟 Generate VIP": cmd_premium,
        "🗂 VIP Codes": cmd_codes,
        "🗂 VIP Codes": cmd_codes,
        "📢 Force Join": cmd_forcejoin,
        "📢 Force Join": cmd_forcejoin,
        "👥 Users": cmd_users,
        "👥 Users": cmd_users,
        "💎 Give Premium": cmd_givepremium,
        "💎 Give Premium": cmd_givepremium,
        "🛠 Maintenance: ON": cmd_maintenance,
        "🛠 Maintenance: OFF": cmd_maintenance,
        "💤 Sleep: ON": cmd_sleep,
        "💤 Sleep: OFF": cmd_sleep,
        "📣 Broadcast": cmd_broadcast,
        "📣 Broadcast": cmd_broadcast,
        "👑 My Plan / Validity": cmd_myplan,
        "👑 My Plan / Validity": cmd_myplan,
        "➕ Add Admin": cmd_addadmin,
        "➕ Add Admin": cmd_addadmin,
        "➖ Remove Admin": cmd_removeadmin,
        "➖ Remove Admin": cmd_removeadmin,
        "📋 Admin List": cmd_adminlist,
        "📋 Admin List": cmd_adminlist,
        "🆘 Support": cmd_support,
        "🆘 Support": cmd_support,
        "🧹 Clean Temp": cmd_clean,
        "🧹 Clean Temp": cmd_clean,
        "❌ Hide Menu": cmd_hide,
        "❌ Hide Menu": cmd_hide,
    }
    if text in button_map:
        await button_map[text](update, context)
        return

    if text in ("⏸ Pause / ▶️ Resume", "⏸ Pause / ▶️ Resume"):
        if store.task.active:
            store.task.paused = not store.task.paused
            await update.message.reply_text("⏸ Paused" if store.task.paused else "▶️ Resumed")
        else:
            await update.message.reply_text("ℹ️ अभी कोई active टास्क नहीं चल रहा है।")


async def daily_expiry_reminder_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    today_str = now_ist().strftime("%Y-%m-%d")
    current_dt = now_ist()
    for uid, plan in list(store.premium_users.items()):
        if not plan.get("active"):
            continue
        try:
            exp = datetime.fromisoformat(plan["expires_at"])
        except Exception:
            continue
        if current_dt >= exp:
            plan["active"] = False
            store.save_state()
            try:
                await context.bot.send_message(
                    chat_id=uid,
                    text=f"⛔ *आपका VIP / Premium प्लान समाप्त हो गया है!*\nरिन्यू करें: {store.support_bot}",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass
            continue

        days_left = (exp - current_dt).days
        if days_left <= 5 and plan.get("last_warn_date") != today_str:
            plan["last_warn_date"] = today_str
            store.save_state()
            try:
                await context.bot.send_message(
                    chat_id=uid,
                    text=f"⚠️ *VIP प्लान एक्सपायरी चेतावनी!* केवल *{days_left} दिन* बाकी हैं। संपर्क: {store.support_bot}",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass


async def _start_health_server() -> web.AppRunner:
    async def health_handler(request: web.Request) -> web.Response:
        return web.Response(text="OK - Sanskari Content Saver Bot v3.7 Running")

    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", store.port)
    await site.start()
    logger.info("Health server listening on port %s", store.port)
    return runner


async def run_bot_async() -> None:
    if not store.bot_token:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")

    runner = await _start_health_server()
    ptb_app = Application.builder().token(store.bot_token).build()

    commands_handlers = [
        ("start", cmd_start),
        ("pro", cmd_pro),
        ("reset", cmd_reset),
        ("restart", cmd_restart),
        ("save", cmd_save),
        ("setsavechannel", cmd_setsavechannel),
        ("plan", cmd_plan),
        ("help", cmd_help),
        ("support", cmd_support),
        ("myplan", cmd_myplan),
        ("hide", cmd_hide),
        ("ping", cmd_ping),
        ("id", cmd_id),
        ("login", cmd_login),
        ("logout", cmd_logout),
        ("single", start_single_flow),
        ("extractsingle", start_single_flow),
        ("extract", start_extract_hub),
        ("allmedia", start_allmedia_flow),
        ("extractall", start_allmedia_flow),
        ("grouptopictransfer", start_topic_flow),
        ("extracttopic", start_topic_flow),
        ("settarget", cmd_settarget),
        ("leavetarget", cmd_leavetarget),
        ("dest", cmd_dest),
        ("drive", cmd_drive),
        ("settings", cmd_settings),
        ("caption", cmd_caption),
        ("thumb", cmd_thumb),
        ("filter", cmd_filter),
        ("dupskip", cmd_dupskip),
        ("status", cmd_status),
        ("livelog", cmd_livelog),
        ("pause", cmd_pause),
        ("resume", cmd_resume),
        ("stop", cmd_stop),
        ("cancel", cmd_cancel),
        ("errors", cmd_errors),
        ("clean", cmd_clean),
        ("maintenance", cmd_maintenance),
        ("sleep", cmd_sleep),
        ("users", cmd_users),
        ("givepremium", cmd_givepremium),
        ("premium", cmd_premium),
        ("codes", cmd_codes),
        ("forcejoin", cmd_forcejoin),
        ("stats", cmd_stats),
        ("ban", cmd_ban),
        ("unban", cmd_unban),
        ("broadcast", cmd_broadcast),
        ("addadmin", cmd_addadmin),
        ("removeadmin", cmd_removeadmin),
        ("adminlist", cmd_adminlist),
    ]
    for cmd_name, handler_fn in commands_handlers:
        ptb_app.add_handler(CommandHandler(cmd_name, handler_fn))

    ptb_app.add_handler(CallbackQueryHandler(handle_callback))
    ptb_app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))

    if ptb_app.job_queue:
        ptb_app.job_queue.run_daily(daily_expiry_reminder_job, time=dtime(hour=9, minute=0, tzinfo=IST))
        ptb_app.job_queue.run_repeating(daily_expiry_reminder_job, interval=21600, first=30)

    await ptb_app.initialize()
    await ptb_app.bot.delete_webhook(drop_pending_updates=True)
    await ptb_app.start()
    await ptb_app.updater.start_polling(drop_pending_updates=True)

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await ptb_app.updater.stop()
        await ptb_app.stop()
        await ptb_app.shutdown()
        await reset_user_client()
        clean_temp_directory(store.temp_dir)
        await runner.cleanup()


def main() -> None:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(run_bot_async())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
