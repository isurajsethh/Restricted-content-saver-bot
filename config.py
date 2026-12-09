import json
import os
import re
import secrets
import string
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set

IST = timezone(timedelta(hours=5, minutes=30))

PREMIUM_PLANS = [
    {"id": "12h", "label": "12 घंटे", "price": "₹15", "seconds": 12 * 3600},
    {"id": "24h", "label": "24 घंटे", "price": "₹25", "seconds": 24 * 3600},
    {"id": "3d", "label": "3 दिन", "price": "₹35", "seconds": 3 * 86400},
    {"id": "7d", "label": "7 दिन", "price": "₹50", "seconds": 7 * 86400},
    {"id": "1m", "label": "1 महीना", "price": "₹150", "seconds": 30 * 86400},
    {"id": "3m", "label": "3 महीने", "price": "₹250", "seconds": 90 * 86400},
    {"id": "6m", "label": "6 महीने", "price": "₹350", "seconds": 180 * 86400},
    {"id": "365d", "label": "365 दिन", "price": "₹500", "seconds": 365 * 86400},
]


def _parse_int(value: Optional[str], default: int) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def now_ist() -> datetime:
    return datetime.now(IST)


def format_ist(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d-%m-%Y %I:%M:%S %p IST")


def parse_duration_to_timedelta(raw: str) -> Optional[timedelta]:
    txt = (raw or "").strip().lower().replace(" ", "")
    if not txt:
        return None
    m = re.fullmatch(r"(\d+)(s|m|h|d|month|months)", txt)
    if not m:
        return None
    val = int(m.group(1))
    unit = m.group(2)
    if val <= 0:
        return None
    if unit == "s":
        return timedelta(seconds=val)
    if unit == "m":
        return timedelta(minutes=val)
    if unit == "h":
        return timedelta(hours=val)
    if unit == "d":
        return timedelta(days=val)
    if unit in ("month", "months"):
        return timedelta(days=val * 30)
    return None


@dataclass
class UserPreferences:
    target_chat_id: Optional[int] = None
    target_topic_id: Optional[int] = None
    destination: str = "chat"  # chat, channel, drive

    drive_credentials: Optional[dict] = None
    drive_folder_id: str = ""
    drive_folder_mode: str = "existing"  # existing or new
    drive_custom_folder_name: str = ""

    sample_link: Optional[str] = None
    caption_mode: str = "none"  # none, replace, delete, add, clear, custom
    caption_find: str = ""
    caption_replace: str = ""
    caption_value: str = ""
    thumb_mode: str = "none"  # none, video, pdf, both
    thumb_path: Optional[str] = None
    file_filter: str = "all"  # all, pdf, video (manual only)
    duplicate_skip: bool = True
    auto_skip_errors: bool = True
    style_mode: str = "simple"
    style_theme: str = "light_pink"


@dataclass
class TaskState:
    active: bool = False
    paused: bool = False
    cancelled: bool = False
    stopped: bool = False
    owner_user_id: Optional[int] = None
    mode_label: str = ""
    stage: str = "Idle"
    current_index: int = 0
    total_count: int = 0
    current_file: str = ""
    percent: float = 0.0
    speed_bps: float = 0.0
    eta_seconds: int = 0
    transferred_bytes: int = 0
    total_bytes: int = 0
    dest_label: str = "Direct Chat"
    uploaded_count: int = 0
    drive_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    started_at: float = 0.0
    error_logs: List[str] = field(default_factory=list)


class BotStore:
    def __init__(self) -> None:
        self.bot_token: str = os.getenv("BOT_TOKEN", "").strip()
        self.api_id: int = _parse_int(os.getenv("API_ID"), 0)
        self.api_hash: str = os.getenv("API_HASH", "").strip()
        self.owner_id: int = _parse_int(os.getenv("OWNER_ID"), 8283878643)
        self.support_bot: str = "@Sanskari_DM_Bot"
        self.port: int = _parse_int(os.getenv("PORT"), 10000)

        self.temp_dir: str = os.path.abspath("temp_downloads")
        self.data_dir: str = os.path.abspath("data")
        self.state_file: str = os.path.join(self.data_dir, "bot_state.json")
        os.makedirs(self.temp_dir, exist_ok=True)
        os.makedirs(self.data_dir, exist_ok=True)

        # Per-user runtime sessions: {user_id: session_string}
        self.user_sessions: Dict[int, str] = {}
        # Lifetime free single-download count per user: {user_id: int}
        self.lifetime_free_downloads: Dict[int, int] = {}
        # Extra bonus single-download files granted by Owner per user: {user_id: int}
        self.bonus_free_downloads: Dict[int, int] = {}
        # Temporary ban until ISO timestamp: {user_id: iso_str}
        self.temp_bans: Dict[int, str] = {}
        # Muted users: set of user_ids
        self.muted_users: Set[int] = set()
        # Login attempt counters per user to guard against login spam
        self.login_attempts: Dict[int, int] = {}

        self.maintenance_mode: bool = False
        self.sleep_mode: bool = False
        self.save_channel_id: Optional[int] = _parse_int(os.getenv("SAVE_CHANNEL_ID"), 0) or None
        self.saved_items: Dict[str, dict] = {}
        self.pending_auto_delete: Dict[str, dict] = {}
        self.admins: Set[int] = set()
        self.banned_users: Set[int] = set()
        self.known_users: Dict[int, dict] = {}
        self.seen_file_hashes: Set[str] = set()

        self.force_join_channels: List[dict] = []
        self.vip_codes: Dict[str, dict] = {}
        self.premium_users: Dict[int, dict] = {}

        self.user_prefs: Dict[int, UserPreferences] = {}
        self.task: TaskState = TaskState()
        self.pending_action: Dict[int, str] = {}
        self.pending_payload: Dict[int, dict] = {}
        self.last_error_logs: List[str] = []

        self.load_state()
        if self.owner_id:
            self.known_users.setdefault(
                self.owner_id,
                {"name": "Owner", "username": "", "joined_at": format_ist(now_ist())},
            )

    def get_prefs(self, user_id: int) -> UserPreferences:
        if user_id not in self.user_prefs:
            self.user_prefs[user_id] = UserPreferences()
        return self.user_prefs[user_id]

    def record_user(self, user) -> None:
        if not user:
            return
        uid = int(user.id)
        full_name = f"{user.first_name or ''} {user.last_name or ''}".strip() or "User"
        uname = f"@{user.username}" if getattr(user, "username", None) else ""
        existing = self.known_users.get(uid, {})
        self.known_users[uid] = {
            "name": full_name,
            "username": uname,
            "joined_at": existing.get("joined_at") or format_ist(now_ist()),
        }

    def is_owner(self, user_id: Optional[int]) -> bool:
        return user_id is not None and int(user_id) == self.owner_id

    def is_admin(self, user_id: Optional[int]) -> bool:
        return user_id is not None and (int(user_id) == self.owner_id or int(user_id) in self.admins)

    def is_banned(self, user_id: Optional[int]) -> bool:
        if user_id is None or self.is_owner(user_id):
            return False
        uid = int(user_id)
        if uid in self.banned_users:
            return True
        exp_iso = self.temp_bans.get(uid)
        if exp_iso:
            try:
                if now_ist() < datetime.fromisoformat(exp_iso):
                    return True
                self.temp_bans.pop(uid, None)
                self.save_state()
            except Exception:
                self.temp_bans.pop(uid, None)
        return False

    def is_muted(self, user_id: Optional[int]) -> bool:
        if user_id is None or self.is_owner(user_id):
            return False
        return int(user_id) in self.muted_users

    def has_active_premium(self, user_id: Optional[int]) -> bool:
        if user_id is None:
            return False
        uid = int(user_id)
        plan = self.premium_users.get(uid)
        if not plan or not plan.get("active", False):
            return False
        try:
            exp = datetime.fromisoformat(plan["expires_at"])
            if now_ist() >= exp:
                plan["active"] = False
                self.save_state()
                return False
            return True
        except Exception:
            return False

    def is_authorized(self, user_id: Optional[int]) -> bool:
        if user_id is None:
            return False
        uid = int(user_id)
        if self.is_banned(uid):
            return False
        if uid == self.owner_id or uid in self.admins:
            return True
        return self.has_active_premium(uid)

    def get_free_lifetime_used(self, user_id: int) -> int:
        return int(self.lifetime_free_downloads.get(int(user_id), 0))

    def get_bonus_downloads(self, user_id: int) -> int:
        return int(self.bonus_free_downloads.get(int(user_id), 0))

    def add_bonus_downloads(self, user_id: int, extra_files: int) -> int:
        uid = int(user_id)
        inc = max(1, int(extra_files))
        new_total = self.get_bonus_downloads(uid) + inc
        self.bonus_free_downloads[uid] = new_total
        self.save_state()
        return new_total

    def get_free_total_limit(self, user_id: int) -> int:
        return 5 + self.get_bonus_downloads(user_id)

    def get_free_daily_remaining(self, user_id: int) -> int:
        if self.is_authorized(user_id):
            return 999999
        return max(0, self.get_free_total_limit(user_id) - self.get_free_lifetime_used(user_id))

    def is_free_trial_expired(self, user_id: int) -> bool:
        if self.is_authorized(user_id):
            return False
        return self.get_free_lifetime_used(user_id) >= self.get_free_total_limit(user_id)

    def consume_free_daily_quota(self, user_id: int) -> bool:
        if self.is_authorized(user_id):
            return True
        uid = int(user_id)
        used = self.get_free_lifetime_used(uid)
        if used >= self.get_free_total_limit(uid):
            return False
        self.lifetime_free_downloads[uid] = used + 1
        self.save_state()
        return True

    def grant_premium_duration(self, target_uid: int, duration_label: str, delta: timedelta, code_label: str = "OWNER_GIFT") -> dict:
        uid = int(target_uid)
        activated_dt = now_ist()
        base_dt = activated_dt
        old = self.premium_users.get(uid)
        if old and old.get("active"):
            try:
                old_exp = datetime.fromisoformat(old["expires_at"])
                if old_exp > activated_dt:
                    base_dt = old_exp
            except Exception:
                pass
        expires_dt = base_dt + delta
        plan = {
            "code": code_label,
            "days": duration_label,
            "activated_at": activated_dt.isoformat(),
            "expires_at": expires_dt.isoformat(),
            "activated_str": format_ist(activated_dt),
            "expires_str": format_ist(expires_dt),
            "active": True,
            "last_warn_date": "",
        }
        self.premium_users[uid] = plan
        self.save_state()
        return plan

    def generate_auto_vip_code(self, max_users: int, days: int) -> dict:
        rand_part = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(9))
        code = f"vip2026{rand_part}"
        while code in self.vip_codes:
            rand_part = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(9))
            code = f"vip2026{rand_part}"
        entry = {
            "code": code,
            "max_users": max(1, int(max_users)),
            "days": max(1, int(days)),
            "created_at": format_ist(now_ist()),
            "active": True,
            "redemptions": [],
        }
        self.vip_codes[code] = entry
        self.save_state()
        return entry

    def register_manual_vip_code(self, custom_code: str, max_users: int, days: int) -> tuple:
        cleaned = (custom_code or "").strip()
        if not cleaned or len(cleaned) < 3:
            return False, "⚠️ कृपया कम से कम 3 अक्षरों का कोड लिखें।", None
        if cleaned in self.vip_codes:
            return False, "⚠️ यह कोड पहले से मौजूद है। कोई दूसरा कोड लिखें।", None
        entry = {
            "code": cleaned,
            "max_users": max(1, int(max_users)),
            "days": max(1, int(days)),
            "created_at": format_ist(now_ist()),
            "active": True,
            "redemptions": [],
        }
        self.vip_codes[cleaned] = entry
        self.save_state()
        return True, "OK", entry

    def redeem_vip_code(self, user, raw_code: str) -> tuple:
        code = (raw_code or "").strip()
        uid = int(user.id)
        self.record_user(user)
        if self.is_banned(uid):
            return False, "⛔ आपका अकाउंट बैन है।", None
        entry = self.vip_codes.get(code)
        if not entry:
            return False, "❌ गलत VIP कोड! कृपया सही कोड जांचकर दोबारा भेजें।", None
        if not entry.get("active", True):
            return False, "⛔ यह VIP कोड Owner द्वारा बंद कर दिया गया है।", None
        redemptions = entry.get("redemptions", [])
        if any(int(r.get("user_id", 0)) == uid for r in redemptions):
            return False, "⚠️ आपने यह VIP कोड पहले ही इस्तेमाल कर लिया है।", None
        if len(redemptions) >= int(entry.get("max_users", 1)):
            return False, "⚠️ इस VIP कोड की यूज़र लिमिट पूरी हो चुकी है।", None

        activated_dt = now_ist()
        days = int(entry.get("days", 1))
        base_dt = activated_dt
        old_plan = self.premium_users.get(uid)
        if old_plan and old_plan.get("active"):
            try:
                old_exp = datetime.fromisoformat(old_plan["expires_at"])
                if old_exp > activated_dt:
                    base_dt = old_exp
            except Exception:
                pass
        expires_dt = base_dt + timedelta(days=days)

        uinfo = self.known_users.get(uid, {})
        redemption_record = {
            "user_id": uid,
            "name": uinfo.get("name", "User"),
            "username": uinfo.get("username", ""),
            "activated_at": format_ist(activated_dt),
            "expires_at": format_ist(expires_dt),
        }
        redemptions.append(redemption_record)
        entry["redemptions"] = redemptions

        self.premium_users[uid] = {
            "code": code,
            "days": f"{days} दिन",
            "activated_at": activated_dt.isoformat(),
            "expires_at": expires_dt.isoformat(),
            "activated_str": format_ist(activated_dt),
            "expires_str": format_ist(expires_dt),
            "active": True,
            "last_warn_date": "",
        }
        self.save_state()
        return True, "OK", {"entry": entry, "redemption": redemption_record, "plan": self.premium_users[uid]}

    def save_state(self) -> None:
        payload = {
            "maintenance_mode": self.maintenance_mode,
            "sleep_mode": self.sleep_mode,
            "save_channel_id": self.save_channel_id,
            "saved_items": self.saved_items,
            "admins": sorted(self.admins),
            "banned_users": sorted(self.banned_users),
            "temp_bans": self.temp_bans,
            "muted_users": sorted(self.muted_users),
            "lifetime_free_downloads": {str(k): v for k, v in self.lifetime_free_downloads.items()},
            "bonus_free_downloads": {str(k): v for k, v in self.bonus_free_downloads.items()},
            "known_users": {str(k): v for k, v in self.known_users.items()},
            "force_join_channels": self.force_join_channels,
            "vip_codes": self.vip_codes,
            "premium_users": {str(k): v for k, v in self.premium_users.items()},
        }
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def load_state(self) -> None:
        if not os.path.exists(self.state_file):
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.maintenance_mode = bool(data.get("maintenance_mode", False))
            self.sleep_mode = bool(data.get("sleep_mode", False))
            scid = data.get("save_channel_id")
            self.save_channel_id = int(scid) if scid else self.save_channel_id
            self.saved_items = dict(data.get("saved_items", {}))
            self.admins = {int(x) for x in data.get("admins", [])}
            self.banned_users = {int(x) for x in data.get("banned_users", [])}
            self.temp_bans = dict(data.get("temp_bans", {}))
            self.muted_users = {int(x) for x in data.get("muted_users", [])}
            self.lifetime_free_downloads = {int(k): int(v) for k, v in data.get("lifetime_free_downloads", {}).items()}
            self.bonus_free_downloads = {int(k): int(v) for k, v in data.get("bonus_free_downloads", {}).items()}
            self.known_users = {int(k): v for k, v in data.get("known_users", {}).items()}
            self.force_join_channels = list(data.get("force_join_channels", []))
            self.vip_codes = dict(data.get("vip_codes", {}))
            self.premium_users = {int(k): v for k, v in data.get("premium_users", {}).items()}
        except (OSError, ValueError, json.JSONDecodeError):
            pass


store = BotStore()
