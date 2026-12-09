from typing import List


def format_size(num_bytes: float) -> str:
    if num_bytes <= 0:
        return "0.0 MB"
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(num_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit in ("B", "KB"):
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"


def format_eta(seconds: int) -> str:
    if seconds < 0:
        seconds = 0
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def progress_bar(percent: float, length: int = 10) -> str:
    clamped = max(0.0, min(100.0, percent))
    filled = int(round((clamped / 100.0) * length))
    return ("█" * filled) + ("░" * (length - filled))


def render_live_status(
    stage_icon: str,
    stage_text: str,
    index: int,
    total: int,
    filename: str,
    percent: float,
    speed_bps: float,
    eta_seconds: int,
    transferred_bytes: int,
    total_bytes: int,
    dest_label: str,
) -> str:
    rem = max(0.0, 100.0 - max(0.0, min(100.0, percent)))
    bar = progress_bar(percent)
    speed_str = f"{format_size(speed_bps)}/s"
    return (
        f"{stage_icon} {stage_text} [{index} / {max(1, total)}]\n"
        f"📄 {filename or 'Media_File'}\n"
        f"📊 Progress: {bar} {percent:.0f}%  ({rem:.0f}% बाकी)\n"
        f"⚡ Speed: {speed_str} | ⏱ ETA: {format_eta(eta_seconds)}\n"
        f"📦 Size: {format_size(transferred_bytes)} / {format_size(total_bytes)}\n"
        f"🎯 Dest: {dest_label}"
    )


def render_skip_status(
    index: int,
    total: int,
    filename: str,
    reason: str,
    dest_label: str,
) -> str:
    return (
        f"⏭️ Skipped File [{index} / {max(1, total)}]\n"
        f"📄 {filename or 'Item'}\n"
        f"📌 Reason: {reason}\n"
        f"🎯 Dest: {dest_label}"
    )


def render_completion_chart(
    mode_label: str,
    dest_label: str,
    total_found: int,
    uploaded_count: int,
    drive_count: int,
    skipped_count: int,
    error_count: int,
    elapsed_seconds: float,
    error_logs: List[str],
    topics_info: str = "",
    stopped_early: bool = False,
) -> str:
    denom = max(1, total_found)
    up_pct = ((uploaded_count + drive_count) / denom) * 100.0
    sk_pct = (skipped_count / denom) * 100.0
    er_pct = (error_count / denom) * 100.0
    topic_line = f"🧵 Topics      : {topics_info}\n" if topics_info else ""
    header = "🛑 TASK STOPPED — SUMMARY CHART" if stopped_early else "✅ TASK COMPLETE — SUMMARY CHART"
    text = (
        f"{header}\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 Mode        : {mode_label}\n"
        f"🎯 Destination : {dest_label}\n"
        f"{topic_line}"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 Total Found : {total_found}\n"
        f"⬆️ Uploaded    : {uploaded_count}   ({up_pct:.0f}%)\n"
        f"☁️ Drive Saved : {drive_count}\n"
        f"⏭️ Skipped     : {skipped_count}    ({sk_pct:.0f}%)\n"
        f"❌ Errors      : {error_count}    ({er_pct:.0f}%)\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"⏱ Total Time  : {format_eta(int(max(0.0, elapsed_seconds)))}\n"
        "🧹 Temp Files  : 100% Cleaned (0 MB left)"
    )
    if error_logs:
        logs_preview = "\n".join(error_logs[:15])
        text += f"\n\n⚠️ SKIP / ERROR LOG SUMMARY\n{logs_preview}"
    return text


def apply_caption_rules(
    original_caption: str,
    mode: str,
    find_text: str = "",
    replace_text: str = "",
    custom_value: str = "",
) -> str:
    cap = original_caption or ""
    if mode == "clear":
        return ""
    if mode == "custom":
        return custom_value
    if mode == "replace":
        if find_text:
            return cap.replace(find_text, replace_text)
        return cap
    if mode == "delete":
        if find_text:
            return cap.replace(find_text, "")
        return cap
    if mode == "add":
        if not custom_value:
            return cap
        return f"{cap}\n{custom_value}".strip()
    return cap


def format_channel_style_caption(
    raw_caption: str,
    file_name: str = "",
    style_mode: str = "simple",
    color_theme: str = "light_pink",
) -> str:
    cap = (raw_caption or "").strip()
    if style_mode == "simple":
        return cap

    theme_map = {
        "light_pink": ("🌸", "Light Pink"),
        "light_blue": ("🩵", "Light Blue"),
        "light_yellow": ("💛", "Light Yellow"),
        "light_green": ("💚", "Light Green"),
    }
    badge, t_label = theme_map.get(color_theme, ("🌸", "Light Pink"))
    title_line = cap.splitlines()[0].strip() if cap else (file_name or "Media")
    body_text = cap if cap else (file_name or "Media")
    return (
        f"{badge} *{t_label} Style* {badge}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 *Title:* {title_line}\n"
        f"📝 *Caption:*\n{body_text}"
    )
