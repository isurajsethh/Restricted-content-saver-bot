import os
import shutil
from typing import Iterable, Optional


def safe_remove_file(file_path: Optional[str]) -> None:
    if not file_path:
        return
    try:
        if os.path.isfile(file_path):
            os.remove(file_path)
    except OSError:
        pass


def safe_remove_many(paths: Iterable[Optional[str]]) -> None:
    for p in paths:
        safe_remove_file(p)


def clean_temp_directory(temp_dir: str, keep_files: Optional[set] = None) -> int:
    keep_files = keep_files or set()
    removed = 0
    if not os.path.exists(temp_dir):
        os.makedirs(temp_dir, exist_ok=True)
        return 0
    for entry in os.listdir(temp_dir):
        full_path = os.path.join(temp_dir, entry)
        if os.path.abspath(full_path) in keep_files:
            continue
        try:
            if os.path.isdir(full_path) and not os.path.islink(full_path):
                shutil.rmtree(full_path, ignore_errors=True)
                removed += 1
            else:
                os.remove(full_path)
                removed += 1
        except OSError:
            pass
    return removed
