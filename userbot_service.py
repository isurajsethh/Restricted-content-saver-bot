import asyncio
import os
import re
import time
from typing import Callable, Dict, List, Optional, Tuple

try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

from pyrogram import Client
from pyrogram.errors import FloodWait

from cleanup import safe_remove_file
from config import UserPreferences, store
from drive_service import ensure_drive_folder, upload_file_to_drive
from formatters import apply_caption_rules, format_channel_style_caption

_user_clients: Dict[int, Client] = {}


def parse_telegram_link(link: str) -> Tuple[Optional[object], Optional[int], Optional[int]]:
    cleaned = (link or "").strip()
    m_priv = re.match(r"https?://t\.me/c/(\d+)/(?:(\d+)/)?(\d+)", cleaned)
    if m_priv:
        raw_id = int(f"-100{m_priv.group(1)}")
        topic_id = int(m_priv.group(2)) if m_priv.group(2) else None
        msg_id = int(m_priv.group(3))
        return raw_id, msg_id, topic_id

    m_pub = re.match(r"https?://t\.me/([A-Za-z0-9_]+)/(?:(\d+)/)?(\d+)", cleaned)
    if m_pub:
        username = m_pub.group(1)
        if username.lower() == "c":
            return None, None, None
        topic_id = int(m_pub.group(2)) if m_pub.group(2) else None
        msg_id = int(m_pub.group(3))
        return username, msg_id, topic_id

    m_chat_priv = re.match(r"https?://t\.me/c/(\d+)/?$", cleaned)
    if m_chat_priv:
        return int(f"-100{m_chat_priv.group(1)}"), None, None

    m_chat_pub = re.match(r"https?://t\.me/([A-Za-z0-9_]+)/?$", cleaned)
    if m_chat_pub and m_chat_pub.group(1).lower() != "c":
        return m_chat_pub.group(1), None, None

    return None, None, None


async def get_active_user_client(user_id: Optional[int] = None) -> Optional[Client]:
    uid = int(user_id) if user_id is not None else store.owner_id
    sess = store.user_sessions.get(uid) or store.user_sessions.get(store.owner_id)
    if not store.api_id or not store.api_hash or not sess:
        return None
    cli = _user_clients.get(uid)
    if cli is None:
        cli = Client(
            name=f"sanskari_reader_{uid}_{int(time.time())}",
            api_id=store.api_id,
            api_hash=store.api_hash,
            session_string=sess,
            in_memory=True,
            workers=8,
            max_concurrent_transmissions=6,
        )
        _user_clients[uid] = cli
    if not cli.is_connected:
        await cli.start()
    return cli


async def reset_user_client(user_id: Optional[int] = None) -> None:
    if user_id is not None:
        uid = int(user_id)
        store.user_sessions.pop(uid, None)
        cli = _user_clients.pop(uid, None)
        if cli is not None:
            try:
                if cli.is_connected:
                    await cli.stop()
            except Exception:
                pass
        return

    for uid in list(_user_clients.keys()):
        cli = _user_clients.pop(uid, None)
        if cli is not None:
            try:
                if cli.is_connected:
                    await cli.stop()
            except Exception:
                pass


async def warm_up_peer(client: Client, chat_ref: object) -> None:
    try:
        await client.get_chat(chat_ref)
        return
    except Exception:
        pass
    try:
        async for _ in client.get_dialogs(limit=8):
            pass
    except Exception:
        pass
    try:
        await client.get_chat(chat_ref)
    except Exception:
        pass


async def fetch_messages_range(
    client: Client,
    chat_ref: object,
    start_id: Optional[int] = None,
    end_id: Optional[int] = None,
    limit: int = 2000,
) -> List:
    await warm_up_peer(client, chat_ref)
    chat_obj = await client.get_chat(chat_ref)
    source_id = getattr(chat_obj, "id", chat_ref)
    messages = []

    if start_id and end_id:
        lo, hi = min(int(start_id), int(end_id)), max(int(start_id), int(end_id))
        for b_start in range(lo, hi + 1, 200):
            if store.task.cancelled or store.task.stopped:
                break
            chunk = list(range(b_start, min(b_start + 200, hi + 1)))
            while True:
                try:
                    batch = await client.get_messages(source_id, chunk)
                    if not isinstance(batch, list):
                        batch = [batch] if batch else []
                    messages.extend([m for m in batch if m and not getattr(m, "empty", False) and not getattr(m, "service", False)])
                    break
                except FloodWait as fw:
                    await asyncio.sleep(fw.value + 1)
        return messages

    last_id = 0
    async for m in client.get_chat_history(source_id, limit=1):
        last_id = int(getattr(m, "id", 0) or 0)
        break

    if last_id <= 0:
        return []

    lo = int(start_id) if start_id else 1
    hi = min(last_id, lo + limit - 1) if not start_id else last_id
    if lo > hi:
        return []

    for b_start in range(lo, hi + 1, 200):
        if store.task.cancelled or store.task.stopped:
            break
        chunk = list(range(b_start, min(b_start + 200, hi + 1)))
        while True:
            try:
                batch = await client.get_messages(source_id, chunk)
                if not isinstance(batch, list):
                    batch = [batch] if batch else []
                messages.extend([m for m in batch if m and not getattr(m, "empty", False) and not getattr(m, "service", False)])
                break
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)

    return messages


def classify_message_media(msg) -> Tuple[str, str, int]:
    if getattr(msg, "video", None):
        v = msg.video
        name = getattr(v, "file_name", None) or f"video_{msg.id}.mp4"
        if not name.lower().endswith((".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v")):
            name = f"{name}.mp4"
        return "video", name, int(getattr(v, "file_size", 0) or 0)
    if getattr(msg, "video_note", None):
        vn = msg.video_note
        return "video", f"videonote_{msg.id}.mp4", int(getattr(vn, "file_size", 0) or 0)
    if getattr(msg, "animation", None):
        an = msg.animation
        name = getattr(an, "file_name", None) or f"animation_{msg.id}.mp4"
        return "video", name, int(getattr(an, "file_size", 0) or 0)
    if getattr(msg, "document", None):
        d = msg.document
        name = getattr(d, "file_name", None) or f"doc_{msg.id}"
        mime = (getattr(d, "mime_type", "") or "").lower()
        lower_name = name.lower()
        if "pdf" in mime or lower_name.endswith(".pdf"):
            return "pdf", name, int(getattr(d, "file_size", 0) or 0)
        if "video" in mime or lower_name.endswith((".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts", ".flv")):
            return "video", name, int(getattr(d, "file_size", 0) or 0)
        return "other", name, int(getattr(d, "file_size", 0) or 0)
    if getattr(msg, "audio", None):
        a = msg.audio
        name = getattr(a, "file_name", None) or f"audio_{msg.id}.mp3"
        return "audio", name, int(getattr(a, "file_size", 0) or 0)
    if getattr(msg, "photo", None):
        ph = msg.photo
        sz = int(getattr(ph, "file_size", 0) or 0)
        return "photo", f"photo_{msg.id}.jpg", sz
    return "none", "", 0


def should_apply_thumb(media_kind: str, thumb_mode: str, thumb_path: Optional[str]) -> Optional[str]:
    if not thumb_path or not os.path.exists(thumb_path):
        return None
    if thumb_mode == "both":
        return thumb_path
    if thumb_mode == "video" and media_kind == "video":
        return thumb_path
    if thumb_mode == "pdf" and media_kind == "pdf":
        return thumb_path
    return None


async def process_single_message(
    user_client: Client,
    msg,
    actor_user_id: int,
    prefs: UserPreferences,
    index: int,
    total: int,
    dest_label: str,
    on_progress: Callable,
    sub_folder_name: str = "",
) -> str:
    media_kind, file_name, file_size = classify_message_media(msg)
    if media_kind == "none":
        return "skip:No downloadable media in message"

    filt = prefs.file_filter
    if filt == "pdf" and media_kind != "pdf":
        return f"skip:File filter active (PDF Only) — {file_name}"
    if filt == "video" and media_kind != "video":
        return f"skip:File filter active (Video Only) — {file_name}"

    unique_key = f"{actor_user_id}_{msg.chat.id if getattr(msg, 'chat', None) else 'c'}_{msg.id}_{file_name}_{file_size}"
    if prefs.duplicate_skip and unique_key in store.seen_file_hashes:
        return f"skip:Duplicate file (already processed) — {file_name}"


    local_path: Optional[str] = None
    start_ts = time.monotonic()

    async def dl_hook(current: int, total_bytes_val: int):
        elapsed = max(0.001, time.monotonic() - start_ts)
        speed = current / elapsed
        tot = total_bytes_val or file_size or 1
        pct = (current / tot) * 100.0
        eta = int(max(0.0, (tot - current) / max(1.0, speed)))
        await on_progress(
            "⬇️",
            "Downloading File",
            index,
            total,
            file_name,
            pct,
            speed,
            eta,
            current,
            tot,
            dest_label,
        )

    try:
        safe_fname = re.sub(r"[^A-Za-z0-9._-]", "_", file_name)[:120] or f"file_{msg.id}"
        target_dl_path = os.path.join(store.temp_dir, f"{actor_user_id}_{msg.id}_{safe_fname}")
        try:
            local_path = await user_client.download_media(
                msg,
                file_name=target_dl_path,
                progress=dl_hook,
            )
        except Exception:
            local_path = await user_client.download_media(msg, progress=dl_hook)
        if not local_path or not os.path.exists(local_path):
            return f"error:Download failed — {file_name}"

        store.seen_file_hashes.add(unique_key)
        actual_size = os.path.getsize(local_path)

        base_final_caption = apply_caption_rules(
            original_caption=getattr(msg, "caption", "") or "",
            mode=prefs.caption_mode,
            find_text=prefs.caption_find,
            replace_text=prefs.caption_replace,
            custom_value=prefs.caption_value,
        )
        final_caption = format_channel_style_caption(
            raw_caption=base_final_caption,
            file_name=file_name,
            style_mode=getattr(prefs, "style_mode", "simple"),
            color_theme=getattr(prefs, "style_theme", "light_pink"),
        )
        thumb_to_use = should_apply_thumb(media_kind, prefs.thumb_mode, prefs.thumb_path)

        if prefs.destination == "drive":
            up_start = time.monotonic()
            await on_progress(
                "☁️",
                "Saving to Drive",
                index,
                total,
                file_name,
                50.0,
                actual_size / max(0.001, time.monotonic() - up_start),
                2,
                actual_size // 2,
                actual_size,
                dest_label,
            )
            folder_id = await asyncio.to_thread(
                ensure_drive_folder,
                prefs.drive_credentials,
                prefs.drive_folder_id,
                prefs.drive_folder_mode,
                prefs.drive_custom_folder_name,
                sub_folder_name,
            )
            link = await asyncio.to_thread(
                upload_file_to_drive,
                prefs.drive_credentials,
                local_path,
                file_name,
                folder_id,
            )
            if not link:
                return f"error:Google Drive upload failed — {file_name}"
            await on_progress(
                "☁️",
                "Saving to Drive",
                index,
                total,
                file_name,
                100.0,
                actual_size / max(0.001, time.monotonic() - up_start),
                0,
                actual_size,
                actual_size,
                dest_label,
            )
            return "drive"

        chat_dest = prefs.target_chat_id if (prefs.destination == "channel" and prefs.target_chat_id) else actor_user_id
        up_start = time.monotonic()

        async def ul_hook(current: int, total_bytes_val: int):
            elapsed = max(0.001, time.monotonic() - up_start)
            speed = current / elapsed
            tot = total_bytes_val or actual_size or 1
            pct = (current / tot) * 100.0
            eta = int(max(0.0, (tot - current) / max(1.0, speed)))
            await on_progress(
                "⬆️",
                "Uploading File",
                index,
                total,
                file_name,
                pct,
                speed,
                eta,
                current,
                tot,
                dest_label,
            )

        kwargs = {"caption": final_caption, "progress": ul_hook}
        if prefs.target_topic_id and prefs.destination == "channel":
            kwargs["reply_to_message_id"] = prefs.target_topic_id

        while True:
            try:
                if media_kind == "video":
                    v_kwargs = dict(kwargs)
                    if thumb_to_use:
                        v_kwargs["thumb"] = thumb_to_use
                    v_kwargs["supports_streaming"] = True
                    try:
                        await user_client.send_video(chat_dest, local_path, **v_kwargs)
                    except Exception:
                        d_kwargs = dict(kwargs)
                        if thumb_to_use:
                            d_kwargs["thumb"] = thumb_to_use
                        await user_client.send_document(chat_dest, local_path, **d_kwargs)
                elif media_kind == "photo":
                    await user_client.send_photo(chat_dest, local_path, caption=final_caption, progress=ul_hook)
                elif media_kind == "audio":
                    if thumb_to_use:
                        kwargs["thumb"] = thumb_to_use
                    await user_client.send_audio(chat_dest, local_path, **kwargs)
                else:
                    if thumb_to_use:
                        kwargs["thumb"] = thumb_to_use
                    await user_client.send_document(chat_dest, local_path, **kwargs)
                break
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)

        return "uploaded"
    except Exception as exc:
        return f"error:{file_name} — {exc}"
    finally:
        safe_remove_file(local_path)


# ---------------- INTERACTIVE MOBILE + OTP + 2FA TELEGRAM LOGIN ---------------- #

async def begin_phone_login(api_id: int, api_hash: str, phone_number: str) -> dict:
    clean_phone = re.sub(r"[\s()-]", "", (phone_number or "").strip())
    if not clean_phone.startswith("+"):
        clean_phone = f"+{clean_phone}"
    client = Client(
        name=f"sanskari_login_{int(time.time() * 1000)}",
        api_id=api_id,
        api_hash=api_hash,
        in_memory=True,
        sleep_threshold=5,
    )
    await client.connect()
    try:
        sent_code = await client.send_code(clean_phone)
    except Exception:
        try:
            await client.disconnect()
        except Exception:
            pass
        raise
    return {
        "client": client,
        "phone": clean_phone,
        "phone_code_hash": sent_code.phone_code_hash,
    }


async def submit_otp_login(login_ctx: dict, otp_code: str) -> tuple:
    from pyrogram.errors import SessionPasswordNeeded

    client: Client = login_ctx["client"]
    phone: str = login_ctx["phone"]
    phone_code_hash: str = login_ctx["phone_code_hash"]
    cleaned_otp = "".join(ch for ch in (otp_code or "") if ch.isdigit())
    try:
        await client.sign_in(phone, phone_code_hash, cleaned_otp)
        session_str = await client.export_session_string()
        me = await client.get_me()
        return True, "logged_in", {"session_string": session_str, "me": me}
    except SessionPasswordNeeded:
        return False, "2fa_needed", {}


async def submit_2fa_login(login_ctx: dict, password: str) -> tuple:
    client: Client = login_ctx["client"]
    await client.check_password(password)
    session_str = await client.export_session_string()
    me = await client.get_me()
    return True, "logged_in", {"session_string": session_str, "me": me}


async def activate_exported_session(user_id: int, api_id: int, api_hash: str, session_string: str):
    uid = int(user_id)
    await reset_user_client(uid)
    store.user_sessions[uid] = session_string
    client = Client(
        name=f"sanskari_user_session_{uid}",
        api_id=api_id,
        api_hash=api_hash,
        session_string=session_string,
        in_memory=True,
    )
    await client.start()
    _user_clients[uid] = client
    return await client.get_me()
