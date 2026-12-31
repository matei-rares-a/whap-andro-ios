"""Run the whole conversion on copies, producing two WhatsApp-only iPhone backups.

`converted` holds the merged history. `original` holds the iPhone's WhatsApp data as it was,
so the change can be undone.
"""

from __future__ import annotations

import json
import plistlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import ConversionError
from .android_db import AndroidDatabase
from .crypt15 import SQLITE_MAGIC, decrypt_backup, parse_key
from .ios_backup import CHAT_DB, WhatsAppBackup
from .ios_db import ChatStorage, MediaFolder, MergeReport, read_iphone_lids

SPACE_MARGIN = 1 << 30
PREFERENCES = "Library/Preferences/group.net.whatsapp.WhatsApp.shared.plist"


@dataclass
class ConversionResult:
    converted: Path
    original: Path
    report: MergeReport

    def summary(self) -> str:
        """Describe the outcome without any chat content."""
        report = self.report
        lines = [
            f"Messages added: {report.messages_added}",
            f"Messages already on the iPhone: {report.messages_already_present}",
            f"Chats created / extended: {report.chats_created} / {report.chats_merged}",
            f"Media files added: {report.media_added}",
            f"Media files not found on Android: {report.media_missing}"]
        lines += [f"Not converted, {name}: {count}" for name, count in sorted(report.skipped.items())]
        return "\n".join(lines + [f"Converted backup: {self.converted}", f"Undo backup: {self.original}"])


def _folder_size(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def _open_android(source: Path, key: str, scratch: Path) -> Path:
    with source.open("rb") as stream:
        if stream.read(16) == SQLITE_MAGIC:
            return source
    target = scratch / "msgstore.db"
    decrypt_backup(source, target, parse_key(key))
    return target


def check_android(source: Path, key: str, work: Path) -> str:
    """Decrypt the Android backup temporarily to prove that the key opens it.

    :return: a one-line summary without any chat content.
    :raises ConversionError: if the key is wrong or the backup is unusable.
    """
    if not source.is_file():
        raise ConversionError(f"The Android backup does not exist: {source}")
    with tempfile.TemporaryDirectory(prefix="scratch-", dir=work) as folder:
        android = AndroidDatabase(_open_android(source, key, Path(folder)))
        try:
            messages = android.conn.execute("SELECT COUNT(*) FROM message").fetchone()[0]
            return f"The key works: {len(android.chats())} chats, {messages} entries including system messages."
        finally:
            android.close()


def account_prefix(backup: WhatsAppBackup, scratch: Path) -> str:
    """Return the folder of the account WhatsApp currently uses, "" for the shared root.

    Phones that have held several accounts keep one database per account; writing to an
    inactive one would change nothing the user can see.
    """
    owned = [path.removesuffix(CHAT_DB) for path in backup.database_paths()
             if path.startswith("data/") and path.endswith("/" + CHAT_DB)]
    if not owned:
        if backup.has(CHAT_DB):
            return ""
        raise ConversionError(
            "This iPhone backup has no WhatsApp chats. Open and register WhatsApp on the iPhone, then back it up again.")
    preferences = scratch / "preferences.plist"
    account = None
    if backup.extract(PREFERENCES, preferences):
        try:
            account = plistlib.loads(preferences.read_bytes()).get("active-account")
        except (plistlib.InvalidFileException, ValueError, OverflowError, AttributeError):
            pass  # Handled below: an unknown account is an error unless there is no choice.
    if f"data/{account}/" in owned:
        return f"data/{account}/"
    if account is None and len(owned) == 1 and not backup.has(CHAT_DB):
        return owned[0]
    raise ConversionError("The iPhone holds several WhatsApp accounts and the active one could not be determined.")


def _extract_database(backup: WhatsAppBackup, path: str, scratch: Path) -> Path | None:
    """Extract a database together with its write-ahead log, if the backup holds it."""
    target = scratch / path.rpartition("/")[2]
    if not backup.extract(path, target):
        return None
    backup.extract(path + "-wal", target.with_name(target.name + "-wal"))
    return target


def _fold_log(database: Path) -> None:
    conn = sqlite3.connect(database)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ConversionError("WhatsApp's database in the iPhone backup is damaged. Make a new iPhone backup.")
    except sqlite3.DatabaseError as exc:
        raise ConversionError("WhatsApp's database in the iPhone backup cannot be read. Make a new iPhone backup.") from exc
    finally:
        conn.close()


def _store_chat_db(backup: WhatsAppBackup, path: str, database: Path, scratch: Path) -> None:
    """Store the chat database and give every database without a log an empty one.

    A restore never deletes files, so logs left on the phone would be replayed over the restored
    databases and corrupt them. SQLite treats a log with only an all-zero header as empty.
    """
    backup.put(path, database)
    backup.remove(path + "-wal")
    empty_log, empty_index = scratch / "empty-wal", scratch / "empty-shm"
    empty_log.write_bytes(bytes(32))
    empty_index.write_bytes(b"")
    for name in backup.database_paths():
        if not backup.has(name + "-wal"):
            backup.put(name + "-wal", empty_log)
            backup.put(name + "-shm", empty_index)


def convert(android_backup: Path, iphone_backup: Path, work: Path, *, key: str = "", password: str = "",
            media: Path | None = None, contacts: Path | None = None,
            progress=lambda text: None) -> ConversionResult:
    """Merge an Android WhatsApp backup into a copy of an iPhone backup.

    :param android_backup: msgstore.db.crypt15, or an already decrypted msgstore.db.
    :param iphone_backup: the iPhone backup folder (the one containing Manifest.db).
    :param work: folder where a new, timestamped result folder is created.
    :param key: 64-digit WhatsApp backup key; not needed for a decrypted database.
    :param password: iPhone backup password; not needed for an unencrypted backup.
    :param media: Android's WhatsApp "Media" folder; without it only messages are converted.
    :param contacts: contacts.json written by `pull_android`.
    :return: the result folders and counts.
    :raises ConversionError: on any problem; no partial result is left behind.
    """
    for path, name in ((android_backup, "Android backup"), (media, "Android media folder"), (contacts, "contacts file")):
        if path is not None and not path.exists():
            raise ConversionError(f"The {name} does not exist: {path}")
    if iphone_backup.resolve() in (work.resolve(), *work.resolve().parents):
        raise ConversionError("The work folder must not be inside the iPhone backup.")
    work.mkdir(parents=True, exist_ok=True)
    if media is not None and shutil.disk_usage(work).free < _folder_size(media) + SPACE_MARGIN:
        raise ConversionError("Not enough free disk space for a second copy of the Android media.")

    run = work / f"conversion-{datetime.now():%Y%m%d-%H%M%S}"
    names = json.loads(contacts.read_text(encoding="utf-8")) if contacts else {}
    original = converted = android = storage = None
    try:
        with tempfile.TemporaryDirectory(prefix="scratch-", dir=work) as folder:
            scratch = Path(folder)
            try:
                progress("Decrypting the Android backup")
                database = _open_android(android_backup, key, scratch)
                android = AndroidDatabase(database, names)

                progress("Reading the iPhone backup")
                original = WhatsAppBackup(iphone_backup, run / "original", password)
                converted = WhatsAppBackup(iphone_backup, run / "converted", keybag=original.keybag)
                prefix = account_prefix(original, scratch)
                lid_files = []
                for name in ("LID.sqlite", "ContactsV2.sqlite"):
                    found = _extract_database(original, prefix + name, scratch) or _extract_database(original, name, scratch)
                    if found:
                        lid_files.append(found)
                lids = {**android.phone_to_lid, **read_iphone_lids(lid_files)}

                chat_path = prefix + CHAT_DB
                chat_db = _extract_database(original, chat_path, scratch)
                _fold_log(chat_db)
                _store_chat_db(original, chat_path, chat_db, scratch)
                storage = ChatStorage(chat_db, lids, lambda path, source: converted.put(prefix + path, source), scratch)
                report = storage.merge(android, MediaFolder(media), progress)
                progress("Checking the result")
                storage.finish()
                _store_chat_db(converted, chat_path, chat_db, scratch)
                for backup in (original, converted):
                    if problems := backup.problems():
                        raise ConversionError("The new backup failed its checks: " + "; ".join(problems[:5]))
                    backup.save()
            finally:
                if storage is not None:
                    storage.close()
                if android is not None:
                    android.close()
    except BaseException:
        for backup in (original, converted):
            if backup is not None:
                backup.discard()
        shutil.rmtree(run, ignore_errors=True)
        raise
    return ConversionResult(converted.path, original.path, report)
