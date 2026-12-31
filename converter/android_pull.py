"""Copy the user's own WhatsApp backup, media and contact names from Android over ADB.

Everything here only reads from the phone.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import ConversionError

WHATSAPP_ROOTS = ("/sdcard/Android/media/com.whatsapp/WhatsApp", "/sdcard/WhatsApp")
BACKUP_NAME = "msgstore.db.crypt15"
MEDIA_FOLDERS = (
    "WhatsApp Images", "WhatsApp Video", "WhatsApp Video Notes", "WhatsApp Voice Notes", "WhatsApp Audio",
    "WhatsApp Documents", "WhatsApp Animated Gifs", "WhatsApp Stickers")


def _adb(adb: str, *args: str, timeout: int | None = 60) -> str:
    try:
        done = subprocess.run(
            [adb, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError("The Android phone did not answer in time. Unlock it and try again.") from exc
    if done.returncode:
        raise ConversionError(f"ADB failed: {(done.stderr or done.stdout).strip()[-500:]}")
    return done.stdout


def _exists(adb: str, path: str) -> bool:
    return "yes" in _adb(adb, "shell", f'if [ -e "{path}" ]; then echo yes; else echo no; fi')


def pull_android(adb: str, target: Path, progress=lambda text: None) -> Path:
    """Copy the encrypted chat backup, media and contact names into a new folder.

    :param adb: path of the ADB executable.
    :param target: folder to create; it must not already contain a copy.
    :return: the path of the encrypted backup.
    :raises ConversionError: if the phone or an end-to-end encrypted backup is not available.
    """
    root = next((path for path in WHATSAPP_ROOTS if _exists(adb, f"{path}/Databases/{BACKUP_NAME}")), None)
    if root is None:
        raise ConversionError(
            f"No {BACKUP_NAME} on the phone. In WhatsApp on Android open Settings > Chats > Chat backup > "
            "End-to-end encrypted backup, choose the 64-digit key, then tap Back up.")
    backup = target / BACKUP_NAME
    if backup.exists():
        raise ConversionError(f"{target} already holds an Android copy. Choose a new work folder.")
    media = target / "Media"
    media.mkdir(parents=True, exist_ok=True)
    for name in MEDIA_FOLDERS:
        if _exists(adb, f"{root}/Media/{name}"):
            progress(f"Copying {name} (this can take a long time)")
            _adb(adb, "pull", "-a", f"{root}/Media/{name}", str(media), timeout=None)

    progress("Reading contact names")
    try:
        listing = _adb(adb, "shell", "content query --uri content://com.android.contacts/data/phones "
                                     "--projection display_name:data1")
    except ConversionError:
        progress("Contact names could not be read; phone numbers will be shown for new chats")
        listing = ""
    (target / "contacts.json").write_text(
        json.dumps(parse_contacts(listing), ensure_ascii=False), encoding="utf-8")

    progress("Copying the chat backup")
    # Last on purpose: its presence marks a complete copy.
    _adb(adb, "pull", "-a", f"{root}/Databases/{BACKUP_NAME}", str(backup), timeout=None)
    return backup


def parse_contacts(listing: str) -> dict[str, str]:
    """Turn `content query` output into a map from phone digits to name."""
    contacts = {}
    for name, number in re.findall(r"display_name=(.*?), data1=(.*)$", listing, re.MULTILINE):
        digits = re.sub(r"\D", "", number)
        if digits and name and name != "NULL":
            contacts[digits] = name.strip()
    return contacts
