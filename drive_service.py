import os
import re
from typing import Optional

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive"]


def extract_drive_folder_id(raw_input: str) -> str:
    txt = (raw_input or "").strip()
    if not txt or txt.lower() == "root":
        return ""
    m = re.search(r"/folders/([A-Za-z0-9_-]+)", txt)
    if m:
        return m.group(1)
    m2 = re.search(r"[?&]id=([A-Za-z0-9_-]+)", txt)
    if m2:
        return m2.group(1)
    return txt


def _get_drive_service(credentials_dict: Optional[dict]):
    if not credentials_dict:
        return None
    creds = service_account.Credentials.from_service_account_info(credentials_dict, scopes=SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def ensure_drive_folder(
    credentials_dict: Optional[dict],
    base_folder_id: str,
    folder_mode: str = "existing",
    custom_folder_name: str = "",
    sub_folder_name: str = "",
) -> Optional[str]:
    service = _get_drive_service(credentials_dict)
    if service is None:
        return None

    parent_id = extract_drive_folder_id(base_folder_id) or None

    if folder_mode == "new" and custom_folder_name.strip():
        meta = {
            "name": custom_folder_name.strip(),
            "mimeType": "application/vnd.google-apps.folder",
        }
        if parent_id:
            meta["parents"] = [parent_id]
        created = service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
        parent_id = created.get("id")

    if sub_folder_name.strip():
        safe_sub = sub_folder_name.strip()[:80]
        escaped = safe_sub.replace("'", "\\'")
        query = (
            f"name = '{escaped}' "
            "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        if parent_id:
            query += f" and '{parent_id}' in parents"
        found = (
            service.files()
            .list(q=query, fields="files(id, name)", supportsAllDrives=True, includeItemsFromAllDrives=True)
            .execute()
            .get("files", [])
        )
        if found:
            parent_id = found[0]["id"]
        else:
            meta = {
                "name": safe_sub,
                "mimeType": "application/vnd.google-apps.folder",
            }
            if parent_id:
                meta["parents"] = [parent_id]
            created = service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
            parent_id = created.get("id")

    return parent_id


def upload_file_to_drive(
    credentials_dict: Optional[dict],
    file_path: str,
    file_name: str,
    folder_id: Optional[str] = None,
) -> Optional[str]:
    service = _get_drive_service(credentials_dict)
    if service is None or not os.path.exists(file_path):
        return None

    file_metadata = {"name": file_name}
    if folder_id:
        file_metadata["parents"] = [folder_id]

    media = MediaFileUpload(file_path, resumable=True)
    uploaded = (
        service.files()
        .create(
            body=file_metadata,
            media_body=media,
            fields="id, webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )
    return uploaded.get("webViewLink") or uploaded.get("id")
