from typing import Dict, List, Tuple
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from config import PREMIUM_PLANS


def main_reply_keyboard(
    is_owner: bool = False,
    is_admin: bool = False,
    has_premium_plan: bool = False,
    maintenance_on: bool = False,
    sleep_on: bool = False,
) -> ReplyKeyboardMarkup:
    if is_owner:
        maint_label = "🛠 Maintenance: ON" if maintenance_on else "🛠 Maintenance: OFF"
        sleep_label = "💤 Sleep: ON" if sleep_on else "💤 Sleep: OFF"
        rows = [
            [KeyboardButton("🟢 🔗 Single Link"), KeyboardButton("🟢 📥 All Media"), KeyboardButton("🟢 🧵 Topic Transfer")],
            [KeyboardButton("🟢 ⚙️ Custom Setting"), KeyboardButton("🟢 🎯 Set Target"), KeyboardButton("🟢 ☁️ Drive Mode")],
            [KeyboardButton("🟢 📊 Live Status"), KeyboardButton("🟢 ⏸ Pause / ▶️ Resume"), KeyboardButton("🟢 🛑 Stop Task")],
            [KeyboardButton("🟢 🎟 Generate VIP"), KeyboardButton("🟢 🗂 VIP Codes"), KeyboardButton("🟢 📢 Force Join")],
            [KeyboardButton("🟢 👥 Users"), KeyboardButton("🟢 💎 Give Premium"), KeyboardButton("🟢 📣 Broadcast")],
            [KeyboardButton(f"🟢 {maint_label}"), KeyboardButton(f"🟢 {sleep_label}"), KeyboardButton("🟢 🔐 Login")],
            [KeyboardButton("🟢 🔓 Logout"), KeyboardButton("🟢 📋 Admin List"), KeyboardButton("🟢 ➕ Add Admin")],
            [KeyboardButton("🟢 ➖ Remove Admin"), KeyboardButton("🟢 🧹 Clean Temp"), KeyboardButton("🟢 🆘 Support")],
            [KeyboardButton("🟢 👑 My Plan / Validity"), KeyboardButton("🟢 ❌ Hide Menu")],
        ]
    elif is_admin:
        rows = [
            [KeyboardButton("🟢 🔗 Single Link"), KeyboardButton("🟢 📥 All Media"), KeyboardButton("🟢 🧵 Topic Transfer")],
            [KeyboardButton("🟢 ⚙️ Custom Setting"), KeyboardButton("🟢 🎯 Set Target"), KeyboardButton("🟢 ☁️ Drive Mode")],
            [KeyboardButton("🟢 📊 Live Status"), KeyboardButton("🟢 ⏸ Pause / ▶️ Resume"), KeyboardButton("🟢 🛑 Stop Task")],
            [KeyboardButton("🔐 Login"), KeyboardButton("🔓 Logout"), KeyboardButton("🧹 Clean Temp")],
            [KeyboardButton("🆘 Support"), KeyboardButton("👑 My Plan / Validity"), KeyboardButton("❌ Hide Menu")],
        ]
    elif has_premium_plan:
        rows = [
            [KeyboardButton("🟢 🔗 Single Link"), KeyboardButton("🟢 📥 All Media"), KeyboardButton("🟢 🧵 Topic Transfer")],
            [KeyboardButton("🟢 ⚙️ Custom Setting"), KeyboardButton("🟢 🎯 Set Target"), KeyboardButton("🟢 ☁️ Drive Mode")],
            [KeyboardButton("🟢 📊 Live Status"), KeyboardButton("🟢 ⏸ Pause / ▶️ Resume"), KeyboardButton("🟢 🛑 Stop Task")],
            [KeyboardButton("👑 My Plan / Validity"), KeyboardButton("🔐 Login"), KeyboardButton("🔓 Logout")],
            [KeyboardButton("🆘 Support"), KeyboardButton("🧹 Clean Temp"), KeyboardButton("❌ Hide Menu")],
        ]
    else:
        rows = [
            [KeyboardButton("🔗 Single Link"), KeyboardButton("💎 Premium Plans"), KeyboardButton("🎟 VIP कोड डालें")],
            [KeyboardButton("👑 My Plan / Validity"), KeyboardButton("🔐 Login"), KeyboardButton("🔓 Logout")],
            [KeyboardButton("🆘 Support"), KeyboardButton("🧹 Clean Temp"), KeyboardButton("❌ Hide Menu")],
        ]

    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="कमांड या बटन चुनें...",
    )


def premium_plans_inline_keyboard(support_bot: str) -> InlineKeyboardMarkup:
    clean_bot = support_bot.lstrip("@")
    rows = []
    for i in range(0, len(PREMIUM_PLANS), 2):
        pair = []
        for pl in PREMIUM_PLANS[i : i + 2]:
            txt = f"{pl['label']} — {pl['price']}"
            url = f"https://t.me/{clean_bot}?text=Plan%20Request%3A%20{pl['label'].replace(' ', '%20')}%20({pl['price']})"
            pair.append(InlineKeyboardButton(txt, url=url))
        rows.append(pair)
    rows.append([InlineKeyboardButton("🎟 प्रीमियम VIP कोड यहाँ डालें", callback_data="vip_redeem_start")])
    return InlineKeyboardMarkup(rows)


def vip_code_mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✍️ Manual Code", callback_data="vip_mode_manual"),
            InlineKeyboardButton("⚡ Auto Code", callback_data="vip_mode_auto"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def users_grid_keyboard(users_list: List[Tuple[int, dict]], page: int = 0) -> InlineKeyboardMarkup:
    per_page = 6
    total = len(users_list)
    max_page = max(0, (total - 1) // per_page)
    page = max(0, min(page, max_page))
    chunk = users_list[page * per_page : (page + 1) * per_page]

    btns = []
    for uid, info in chunk:
        name = (info.get("name") or "User")[:14]
        btns.append(InlineKeyboardButton(f"👤 {name} ({uid})", callback_data=f"uinfo:{uid}:{page}"))

    rows = [btns[i : i + 2] for i in range(0, len(btns), 2)]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"upage:{page - 1}"))
    if page < max_page:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"upage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")])
    return InlineKeyboardMarkup(rows)


def user_actions_keyboard(target_uid: int, page: int = 0) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🚫 Ban (Time)", callback_data=f"uact:banmenu:{target_uid}:{page}"),
            InlineKeyboardButton("🔇 Mute", callback_data=f"uact:mute:{target_uid}:{page}"),
        ],
        [
            InlineKeyboardButton("✅ Unban / Unmute", callback_data=f"uact:unban:{target_uid}:{page}"),
            InlineKeyboardButton("🔓 Logout User", callback_data=f"uact:logout:{target_uid}:{page}"),
        ],
        [
            InlineKeyboardButton("➕ Plus Video", callback_data=f"uact:plusvideo:{target_uid}:{page}"),
            InlineKeyboardButton("💎 Give Premium", callback_data=f"uact:giveprem:{target_uid}:{page}"),
        ],
        [InlineKeyboardButton("⬅️ Back to Users", callback_data=f"upage:{page}")],
    ])


def ban_duration_keyboard(target_uid: int, page: int = 0) -> InlineKeyboardMarkup:
    presets = ["20s", "3m", "1h", "15h", "1d", "100d"]
    rows = []
    for i in range(0, len(presets), 2):
        row = []
        for dur in presets[i : i + 2]:
            row.append(InlineKeyboardButton(f"⏱ {dur}", callback_data=f"uact:ban_dur:{target_uid}:{dur}:{page}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("⛔ Permanent Ban", callback_data=f"uact:ban_perm:{target_uid}:{page}")])
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data=f"uinfo:{target_uid}:{page}")])
    return InlineKeyboardMarkup(rows)


def give_premium_duration_keyboard(target_uid: int, page: int = 0) -> InlineKeyboardMarkup:
    presets = ["2h", "10m", "12h", "13d", "6month", "12month"]
    rows = []
    for i in range(0, len(presets), 2):
        row = []
        for dur in presets[i : i + 2]:
            row.append(InlineKeyboardButton(f"💎 {dur}", callback_data=f"uact:prem_dur:{target_uid}:{dur}:{page}"))
        rows.append(row)
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data=f"uinfo:{target_uid}:{page}")])
    return InlineKeyboardMarkup(rows)


def single_download_dest_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💬 Yahi Chat Par Bhejen", callback_data="single_dest_chat"),
            InlineKeyboardButton("📢 Target Channel Me Bhejen", callback_data="single_dest_channel"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def topic_transfer_three_mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✨ Koi Bhi Ek Link (Auto Topic Detect)", callback_data="topic_auto_detect")],
        [InlineKeyboardButton("📌 First & Last Link (Topic Range)", callback_data="topic_first_last")],
        [InlineKeyboardButton("📚 Pura Group / Channel Link (Sare Topics)", callback_data="topic_full_chat")],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def vip_redeem_prompt_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎟 प्रीमियम VIP कोड यहाँ डालें", callback_data="vip_redeem_start")],
    ])


def force_join_user_keyboard(missing_channels: List[dict]) -> InlineKeyboardMarkup:
    rows = []
    for idx, ch in enumerate(missing_channels, start=1):
        title = ch.get("title") or f"Channel / Group {idx}"
        link = ch.get("invite_link") or ""
        if link.startswith("http"):
            rows.append([InlineKeyboardButton(f"📢 Join {title}", url=link)])
    rows.append([InlineKeyboardButton("✅ Joined / Verify करें", callback_data="fjoin_verify")])
    return InlineKeyboardMarkup(rows)


def force_join_owner_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add Channel/Group", callback_data="fj_add")],
        [InlineKeyboardButton("🔄 Replace Channel/Group", callback_data="fj_replace")],
        [InlineKeyboardButton("🗑 Delete Channel/Group", callback_data="fj_delete")],
        [InlineKeyboardButton("📋 Force Join List", callback_data="fj_list")],
    ])


def vip_codes_grid_keyboard(vip_codes: Dict[str, dict]) -> InlineKeyboardMarkup:
    buttons = []
    for code, entry in vip_codes.items():
        redemptions = entry.get("redemptions", [])
        max_u = int(entry.get("max_users", 1))
        if not entry.get("active", True):
            tag = "Stopped"
        elif len(redemptions) >= max_u:
            tag = "Used"
        elif len(redemptions) > 0:
            tag = f"Used {len(redemptions)}/{max_u}"
        else:
            tag = "Unused"
        buttons.append(InlineKeyboardButton(f"{code} [{tag}]", callback_data=f"vipinfo:{code}"))

    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton("➕ Generate New VIP Code", callback_data="vip_new_gen")])
    return InlineKeyboardMarkup(rows)


def vip_code_detail_keyboard(code: str, primary_user_id: int = 0) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("🛑 Stop Code/Plan", callback_data=f"vipact:stop:{code}"),
            InlineKeyboardButton("🗑 Delete Code", callback_data=f"vipact:del:{code}"),
        ]
    ]
    if primary_user_id:
        rows.append([
            InlineKeyboardButton("🚫 Ban User", callback_data=f"vipact:ban:{code}:{primary_user_id}"),
            InlineKeyboardButton("✅ Unban User", callback_data=f"vipact:unban:{code}:{primary_user_id}"),
        ])
    rows.append([InlineKeyboardButton("⬅️ Back to VIP Codes", callback_data="vipact:back")])
    return InlineKeyboardMarkup(rows)


def extract_hub_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔗 Extract Single Link", callback_data="hub_single")],
        [InlineKeyboardButton("📥 Extract All Media", callback_data="hub_allmedia")],
        [InlineKeyboardButton("🧵 Extract Group Topics", callback_data="hub_topic")],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def all_media_mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📌 First & Last Link", callback_data="allmedia_range")],
        [InlineKeyboardButton("📍 Koi Bhi Link", callback_data="allmedia_from_any")],
        [InlineKeyboardButton("🚀 Sidha Channel/Group Link Dalen", callback_data="allmedia_direct")],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def destination_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Direct Chat", callback_data="dest_chat")],
        [InlineKeyboardButton("📢 Target Channel/Group", callback_data="dest_channel")],
        [InlineKeyboardButton("☁️ Google Drive", callback_data="dest_drive")],
    ])


def caption_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✏️ Replace Text", callback_data="cs_cap_replace"),
            InlineKeyboardButton("🗑 Delete Text", callback_data="cs_cap_delete"),
        ],
        [
            InlineKeyboardButton("➕ Add Text", callback_data="cs_cap_add"),
            InlineKeyboardButton("🧼 Clear Caption", callback_data="cs_cap_clear"),
        ],
        [
            InlineKeyboardButton("📝 Custom Caption", callback_data="cs_cap_custom"),
            InlineKeyboardButton("🔄 Reset Caption", callback_data="cs_cap_reset"),
        ],
        [InlineKeyboardButton("✅ Done", callback_data="cs_done")],
    ])


def custom_setting_keyboard(file_filter: str, dup_skip: bool, auto_skip: bool, has_link: bool) -> InlineKeyboardMarkup:
    link_label = "🔗 Add Link (Set ✅)" if has_link else "🔗 Add Link"
    filter_label = f"🗂 File Filter: {file_filter.upper()}"
    dup_label = f"♻️ Duplicate Skip: {'ON' if dup_skip else 'OFF'}"
    err_label = f"⚠️ Auto-Skip Errors: {'ON' if auto_skip else 'OFF'}"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(link_label, callback_data="cs_add_link")],
        [
            InlineKeyboardButton("✏️ Replace", callback_data="cs_cap_replace"),
            InlineKeyboardButton("🗑 Delete Caption", callback_data="cs_cap_clear"),
        ],
        [
            InlineKeyboardButton("✂️ Delete Text", callback_data="cs_cap_delete"),
            InlineKeyboardButton("➕ Add Text", callback_data="cs_cap_add"),
        ],
        [
            InlineKeyboardButton("📝 Custom Caption", callback_data="cs_cap_custom"),
            InlineKeyboardButton("🔄 Reset Caption", callback_data="cs_cap_reset"),
        ],
        [InlineKeyboardButton("🖼 Thumbnail", callback_data="cs_thumb_menu")],
        [
            InlineKeyboardButton(filter_label, callback_data="cs_toggle_filter"),
            InlineKeyboardButton(dup_label, callback_data="cs_toggle_dup"),
        ],
        [
            InlineKeyboardButton(err_label, callback_data="cs_toggle_err"),
            InlineKeyboardButton("💾 Save", callback_data="cs_done"),
        ],
    ])


def thumbnail_choice_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎬 Video", callback_data="thumb_video"),
            InlineKeyboardButton("📄 PDF", callback_data="thumb_pdf"),
        ],
        [
            InlineKeyboardButton("🌗 Dono Per", callback_data="thumb_both"),
            InlineKeyboardButton("❌ Cancel", callback_data="thumb_cancel"),
        ],
    ])


def drive_setup_keyboard(has_json: bool) -> InlineKeyboardMarkup:
    json_btn = "🔑 Update Drive JSON (Set ✅)" if has_json else "🔑 Upload / Paste Drive JSON"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(json_btn, callback_data="drive_set_json")],
        [InlineKeyboardButton("📂 Existing Folder (Purana Folder)", callback_data="drive_existing")],
        [InlineKeyboardButton("📁 Create New Folder (Naya Folder)", callback_data="drive_new")],
        [InlineKeyboardButton("✅ Use Current Drive Config", callback_data="drive_done")],
    ])


def channel_style_mode_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🟢 Simple Mode", callback_data="cstyle_simple"),
            InlineKeyboardButton("🟢 Custom Mode", callback_data="cstyle_custom"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])


def custom_color_theme_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🟢 🌸 Light Pink", callback_data="ctheme_light_pink"),
            InlineKeyboardButton("🟢 🩵 Light Blue", callback_data="ctheme_light_blue"),
        ],
        [
            InlineKeyboardButton("🟢 💛 Light Yellow", callback_data="ctheme_light_yellow"),
            InlineKeyboardButton("🟢 💚 Light Green", callback_data="ctheme_light_green"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel_flow")],
    ])
