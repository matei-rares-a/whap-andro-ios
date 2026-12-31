"""Merge Android messages into a copy of WhatsApp's iPhone `ChatStorage.sqlite`.

The schema is Core Data's: tables start with Z, primary keys are tracked in Z_PRIMARYKEY and
relations are stored on both sides. Private flag values differ between WhatsApp versions, so
they are learned from rows WhatsApp itself wrote and only fall back to known values.
"""

from __future__ import annotations

import base64
import hashlib
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import ConversionError
from .android_db import (
    AUDIO, CONTACT, DOCUMENT, GIF, IMAGE, LOCATION, MEDIA_KINDS, STICKER, TEXT, VIDEO, VIDEO_NOTE, AndroidDatabase,
    Chat, Message)

APPLE_EPOCH = 978_307_200
IOS_TYPES = {
    TEXT: 0, IMAGE: 1, VIDEO: 2, AUDIO: 3, CONTACT: 4, LOCATION: 5, DOCUMENT: 8, GIF: 11, STICKER: 15,
    VIDEO_NOTE: 54}
LINK_FLAG = 0x8000
EPOCH = "ZIDENTITYVERIFICATIONEPOCH"
NOT_CHAT_CONTENT = "ZMESSAGETYPE NOT IN (6, 10)"
RELATIONS = {
    "ZCHATSESSION", "ZGROUPMEMBER", "ZLASTSESSION", "ZMEDIAITEM", "ZMESSAGEINFO", "ZPARENTMESSAGE", "ZMESSAGE",
    "ZGROUPINFO", "ZLASTMESSAGE", "ZPROPERTIES"}
LEARNED = {
    "ZWAMESSAGE": {"ZFLAGS", "ZMESSAGESTATUS", "ZSPOTLIGHTSTATUS", "ZDATAITEMVERSION", "ZGROUPEVENTTYPE"},
    "ZWACHATSESSION": {"ZFLAGS", "ZSPOTLIGHTSTATUS"},
    "ZWAMEDIAITEM": {"ZMEDIAORIGIN", "ZCLOUDSTATUS"},
}
SAFE_EXTENSION = re.compile(r"\.[a-z0-9]{1,8}")
THUMBNAIL_SIZE = 72


def apple_time(milliseconds: int) -> float:
    """Convert Unix milliseconds to seconds since 2001-01-01 UTC."""
    return milliseconds / 1000 - APPLE_EPOCH


@dataclass
class MergeReport:
    chats_created: int = 0
    chats_merged: int = 0
    messages_added: int = 0
    messages_already_present: int = 0
    media_added: int = 0
    media_missing: int = 0
    skipped: dict[str, int] = field(default_factory=dict)


def document_name(message: Message) -> str:
    """Return the name to show for a document, falling back to its file on Android."""
    return message.file_name or (message.file_path or "").rpartition("/")[2] or "Document"


class MediaFolder:
    """Find Android media by the path stored in the database."""

    def __init__(self, root: Path | None):
        self.root = root.resolve() if root else None
        self._by_name: dict[str, list[Path]] | None = None

    def find(self, stored_path: str | None, size: int | None) -> Path | None:
        """Return the file, or None when it is absent or cannot be identified with certainty."""
        if self.root is None or not stored_path:
            return None
        relative = stored_path.replace("\\", "/").lstrip("/")
        for candidate in (self.root / relative, self.root / relative.removeprefix("Media/")):
            resolved = candidate.resolve()
            if resolved.is_relative_to(self.root) and resolved.is_file():
                return resolved
        if self._by_name is None:
            self._by_name = {}
            for path in self.root.rglob("*"):
                if path.is_file():
                    self._by_name.setdefault(path.name, []).append(path)
        same = self._by_name.get(relative.rpartition("/")[2], [])
        if size:
            same = [path for path in same if path.stat().st_size == size]
        return same[0] if len(same) == 1 else None


def make_thumbnail(source: Path, target: Path) -> tuple[int, int] | None:
    """Write a small square JPEG preview; return the picture's size, or None if unreadable."""
    from PIL import Image, ImageOps

    try:
        with Image.open(source) as opened:
            opened.draft("RGB", (THUMBNAIL_SIZE * 4, THUMBNAIL_SIZE * 4))
            preview = ImageOps.fit(
                ImageOps.exif_transpose(opened).convert("RGB"), (THUMBNAIL_SIZE, THUMBNAIL_SIZE))
        preview.save(target, "JPEG", quality=70)
        with Image.open(source) as opened:
            width, height = opened.size
            return (height, width) if opened.getexif().get(0x0112, 1) >= 5 else (width, height)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


class ChatStorage:
    """A writable working copy of ChatStorage.sqlite.

    :param path: the working copy.
    :param lids: map from phone JID to LID, gathered from both phones.
    :param store_media: called with (backup path, local file) for each media file to add.
    :param scratch: folder for temporary thumbnails.
    """

    def __init__(self, path: Path, lids: dict[str, str], store_media, scratch: Path):
        self.lids = lids
        self.store_media = store_media
        self.scratch = scratch
        self.report = MergeReport()
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.columns = {
            name: {row[1]: (row[2] or "").upper() for row in self.conn.execute(f'PRAGMA table_info("{name}")')}
            for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        needed = {"Z_PRIMARYKEY", "ZWACHATSESSION", "ZWAMESSAGE", "ZWAMEDIAITEM", "ZWAGROUPMEMBER", "ZWAGROUPINFO"}
        if missing := needed - self.columns.keys():
            self.conn.close()
            raise ConversionError(f"Unsupported iPhone WhatsApp database (missing {', '.join(sorted(missing))}).")
        self.entities = {
            "Z" + row["Z_NAME"].upper(): [row["Z_ENT"], row["Z_MAX"] or 0]
            for row in self.conn.execute("SELECT Z_ENT, Z_NAME, Z_MAX FROM Z_PRIMARYKEY") if row["Z_NAME"]}
        for table, entity in self.entities.items():
            if "Z_PK" in self.columns.get(table, ()):
                entity[1] = max(entity[1], self._scalar(f'SELECT MAX(Z_PK) FROM "{table}"') or 0)
        self.last_native_message = self.entities.get("ZWAMESSAGE", [0, 0])[1]
        # Core Data triggers can call functions that only exist inside iOS.
        self.triggers = self.conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall()
        for trigger in self.triggers:
            self.conn.execute(f'DROP TRIGGER "{trigger["name"]}"')
        self.original_messages = self._scalar("SELECT COUNT(*) FROM ZWAMESSAGE")
        self._defaults: dict[tuple, dict] = {}
        self.touched: set[int] = set()
        try:
            self._learn()
        except BaseException:
            self.conn.close()
            raise

    def _scalar(self, sql: str, values=()):
        row = self.conn.execute(sql, values).fetchone()
        return row[0] if row else None

    def _common(self, table: str, column: str, where: str = "1"):
        return self._scalar(
            f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL AND {where} "
            f"GROUP BY {column} ORDER BY COUNT(*) DESC LIMIT 1")

    def _learn(self) -> None:
        native_direct = (
            "SELECT m.{0} FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION "
            "WHERE m.{0} IS NOT NULL AND s.ZSESSIONTYPE = {1} AND m.ZISFROMME = {2} ORDER BY m.Z_PK DESC LIMIT 1")
        peer = (self._scalar(native_direct.format("ZFROMJID", 0, 0))
                or self._scalar(native_direct.format("ZTOJID", 0, 1)) or "")
        self.peer_is_lid = peer.endswith("@lid")
        self.own_jid_group = self._scalar(native_direct.format("ZTOJID", 1, 0))
        self.own_jid_direct = self._scalar(native_direct.format("ZTOJID", 0, 0))
        session = self._scalar(
            "SELECT ZCONTACTJID FROM ZWACHATSESSION WHERE ZSESSIONTYPE = 0 AND ZCONTACTJID IS NOT NULL "
            "ORDER BY Z_PK DESC LIMIT 1") or ""
        self.session_is_lid = session.endswith("@lid")
        member = self._scalar(
            "SELECT ZMEMBERJID FROM ZWAGROUPMEMBER WHERE ZMEMBERJID IS NOT NULL ORDER BY Z_PK DESC LIMIT 1") or ""
        self.member_is_lid = member.endswith("@lid")
        self.uses_properties = (
            {"ZWACHATPROPERTIES"} <= self.columns.keys() & self.entities.keys()
            and "ZPROPERTIES" in self.columns["ZWACHATSESSION"]
            and bool(self._scalar("SELECT 1 FROM ZWACHATSESSION WHERE ZPROPERTIES IS NOT NULL LIMIT 1")))
        names = self.conn.execute(
            "SELECT ZPUSHNAME FROM ZWAMESSAGE WHERE ZPUSHNAME <> '' LIMIT 50").fetchall()
        # Recent versions store an encoded structure here instead of a plain name.
        self.plain_push_names = not any(re.fullmatch(r"[A-Za-z0-9+/]{8,}={0,2}", row[0]) for row in names)

    def _base_values(self, table: str, *filters: str) -> dict:
        """Return values for columns WhatsApp always fills, using the closest native rows."""
        cache_key = (table, filters)
        if cache_key in self._defaults:
            return self._defaults[cache_key]
        values = {}
        has_rows = self._scalar(f"SELECT 1 FROM {table} LIMIT 1")
        for column, kind in self.columns[table].items():
            if column.startswith("Z_") or column in RELATIONS or "TIMESTAMP" in kind or "DATE" in column:
                continue
            if column in LEARNED.get(table, ()):
                for size in range(len(filters), -1, -1):
                    value = self._common(table, column, " AND ".join(filters[:size]) or "1")
                    if value is not None:
                        values[column] = value
                        break
            elif has_rows and re.search(r"INT|FLOAT|REAL|DOUBLE", kind):
                if not self._scalar(f"SELECT 1 FROM {table} WHERE {column} IS NULL LIMIT 1"):
                    values[column] = 0
        self._defaults[cache_key] = values
        return values

    def _insert(self, table: str, base: dict, values: dict) -> int:
        if table not in self.entities:
            raise ConversionError(f"Unsupported iPhone WhatsApp database (no entity for {table}).")
        entity = self.entities[table]
        entity[1] += 1
        known = {name: value for name, value in values.items() if name in self.columns[table]}
        row = {**base, **known, "Z_PK": entity[1], "Z_ENT": entity[0], "Z_OPT": 1}
        self.conn.execute(
            f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        return entity[1]

    def _update(self, table: str, key: int, values: dict) -> None:
        known = {name: value for name, value in values.items() if name in self.columns[table]}
        if known:
            self.conn.execute(
                f"UPDATE {table} SET {', '.join(f'{name} = ?' for name in known)} WHERE Z_PK = ?",
                [*known.values(), key])

    def merge(self, android: AndroidDatabase, media: MediaFolder, progress=lambda text: None) -> MergeReport:
        """Add every Android chat, skipping messages the iPhone already has."""
        chats = android.chats()
        for number, chat in enumerate(chats, 1):
            if number == 1 or number % 10 == 0 or number == len(chats):
                progress(f"Converting chat {number} of {len(chats)}")
            self._merge_chat(chat, android, media)
        for table, (entity, highest) in self.entities.items():
            self.conn.execute("UPDATE Z_PRIMARYKEY SET Z_MAX = ? WHERE Z_ENT = ?", (highest, entity))
        self.report.skipped = dict(android.skipped)
        return self.report

    def _find_session(self, chat: Chat, lid: str | None):
        keys = [chat.jid] + ([lid] if lid else [])
        marks = ",".join("?" * len(keys))
        return self.conn.execute(
            # Status lists and the like can name the same person, but are not the conversation.
            f"SELECT * FROM ZWACHATSESSION WHERE (ZCONTACTJID IN ({marks}) OR ZCONTACTIDENTIFIER IN ({marks})) "
            "AND (ZSESSIONTYPE = 0 OR ?) ORDER BY ZSESSIONTYPE, ZCONTACTJID IS NULL, Z_PK LIMIT 1",
            [*keys * 2, chat.is_group]).fetchone()

    def _create_session(self, chat: Chat, lid: str | None) -> int:
        kind = int(chat.is_group)
        base = {"ZFLAGS": 256 if chat.is_group else 272, **self._base_values("ZWACHATSESSION", f"ZSESSIONTYPE = {kind}")}
        is_phone = chat.jid.endswith("@s.whatsapp.net")
        key = self._insert("ZWACHATSESSION", base, {
            "ZCONTACTJID": lid if lid and self.session_is_lid else chat.jid,
            "ZCONTACTIDENTIFIER": chat.jid if is_phone else None,
            "ZPARTNERNAME": chat.name or ("+" if is_phone else "") + chat.jid.split("@")[0],
            "ZSESSIONTYPE": kind, "ZARCHIVED": int(chat.archived), "ZMESSAGECOUNTER": 0, "ZUNREADCOUNT": 0,
            "ZHIDDEN": 0, "ZREMOVED": 0})
        if "ZETAG" in self.columns["ZWACHATSESSION"]:
            self._update("ZWACHATSESSION", key, {
                "ZETAG": self._common("ZWACHATSESSION", "ZETAG", f"ZSESSIONTYPE = {kind}")})
        if chat.is_group:
            info = self._insert("ZWAGROUPINFO", self._base_values("ZWAGROUPINFO"), {
                "ZCHATSESSION": key, "ZCREATIONDATE": apple_time(chat.created_ms) if chat.created_ms else None})
            self._update("ZWACHATSESSION", key, {"ZGROUPINFO": info})
        if self.uses_properties:
            properties = self._insert(
                "ZWACHATPROPERTIES", self._base_values("ZWACHATPROPERTIES"), {"ZCHATSESSION": key})
            self._update("ZWACHATSESSION", key, {"ZPROPERTIES": properties})
        self.report.chats_created += 1
        return key

    def _merge_chat(self, chat: Chat, android: AndroidDatabase, media: MediaFolder) -> None:
        lid = None if chat.is_group else chat.lid or self.lids.get(chat.jid)
        session = self._find_session(chat, lid)
        known = {(row[0], bool(row[1])) for row in self.conn.execute(
            "SELECT ZSTANZAID, ZISFROMME FROM ZWAMESSAGE WHERE ZCHATSESSION = ?", (session["Z_PK"],))} if session else set()
        key = session["Z_PK"] if session else None
        members: dict[str, int] = {}
        added = 0
        for message in android.messages(chat):
            if (message.key_id, message.from_me) in known:
                self.report.messages_already_present += 1
                continue
            if chat.is_group and not message.from_me and not message.sender:
                # Early Android versions stored some group notices as text without a sender.
                android.skipped["group messages without a sender"] += 1
                continue
            known.add((message.key_id, message.from_me))
            if added == 0:
                if key is None:
                    key = self._create_session(chat, lid)
                else:
                    self.report.chats_merged += 1
                if chat.is_group:
                    members = self._load_members(key)
                    for member in chat.members:
                        self._member(key, members, member.jid, android, member.is_admin, True)
            member_key = None
            if chat.is_group and message.sender:
                member_key = self._member(key, members, message.sender, android, False, False)
            self._add_message(chat, lid, key, message, member_key, android, media)
            added += 1
        if added:
            self.report.messages_added += added
            self._finish_session(key)

    def _load_members(self, session: int) -> dict[str, int]:
        return {row["ZMEMBERJID"]: row["Z_PK"] for row in self.conn.execute(
            "SELECT Z_PK, ZMEMBERJID FROM ZWAGROUPMEMBER WHERE ZCHATSESSION = ? AND ZMEMBERJID IS NOT NULL", (session,))}

    def _member(self, session: int, members: dict[str, int], jid: str, android: AndroidDatabase,
                admin: bool, active: bool) -> int:
        lid = self.lids.get(jid)
        for candidate in (jid, lid):
            if candidate in members:
                return members[candidate]
        stored = lid if lid and self.member_is_lid else jid
        members[stored] = self._insert("ZWAGROUPMEMBER", self._base_values("ZWAGROUPMEMBER"), {
            "ZCHATSESSION": session, "ZMEMBERJID": stored, "ZISADMIN": int(admin), "ZISACTIVE": int(active),
            "ZCONTACTNAME": android.contact_name(jid) or jid.split("@")[0]})
        return members[stored]

    def _add_message(self, chat: Chat, lid: str | None, session: int, message: Message, member: int | None,
                     android: AndroidDatabase, media: MediaFolder) -> None:
        kind = IOS_TYPES[message.kind]
        mine = int(message.from_me)
        moment = apple_time(message.timestamp_ms)
        remote = chat.jid if chat.is_group else (lid if lid and self.peer_is_lid else chat.jid)
        is_media = message.kind in MEDIA_KINDS
        own = self.own_jid_group if chat.is_group else self.own_jid_direct
        same_chats = f"ZCHATSESSION IN (SELECT Z_PK FROM ZWACHATSESSION WHERE ZSESSIONTYPE = {int(chat.is_group)})"
        base = {"ZFLAGS": 16_777_280 if mine else 16_777_216, "ZMESSAGESTATUS": 0, **self._base_values(
            "ZWAMESSAGE", f"ZISFROMME = {mine}", NOT_CHAT_CONTENT, same_chats, f"ZMESSAGETYPE = {kind}")}
        base["ZFLAGS"] &= ~LINK_FLAG
        if mine:
            # Delivered to one person and sent to a group are different states.
            base["ZMESSAGESTATUS"] = 6 if chat.is_group else 8
        month = datetime.fromtimestamp(message.timestamp_ms / 1000, timezone.utc).strftime("%Y-%m")
        # Voice messages and stickers do not appear in the chat's media browser.
        section = None if not is_media or message.voice or message.kind == STICKER else month
        text = message.text if message.kind == TEXT else None
        if message.kind == DOCUMENT:
            section, text = f"doc-{month}", document_name(message)
        key = self._insert("ZWAMESSAGE", base, {
            "ZCHATSESSION": session, "ZLASTSESSION": None,
            "ZGROUPMEMBER": member, "ZISFROMME": mine, "ZMESSAGETYPE": kind, "ZSTARRED": int(message.starred),
            "ZSORT": None, "ZMESSAGEDATE": moment, "ZSENTDATE": moment, "ZSTANZAID": message.key_id,
            "ZFROMJID": None if mine else remote, "ZTOJID": remote if mine else own,
            "ZTEXT": text,
            "ZPUSHNAME": android.contact_name(message.sender) if message.sender and self.plain_push_names else None,
            "ZMEDIASECTIONID": section})
        if message.kind != TEXT:
            folder = chat.jid if chat.is_group else lid or chat.jid
            item = self._add_media_item(key, kind, message, folder, media)
            self._update("ZWAMESSAGE", key, {"ZMEDIAITEM": item})

    def _add_media_item(self, message_key: int, kind: int, message: Message, folder: str, media: MediaFolder) -> int:
        values: dict = {"ZMESSAGE": message_key}
        if message.kind == LOCATION:
            values.update(ZLATITUDE=message.latitude, ZLONGITUDE=message.longitude or 0, ZTITLE=message.place)
        elif message.kind == CONTACT:
            name = re.search(r"^FN[^:\r\n]*:(.*)$", message.vcard, re.MULTILINE)
            title = name.group(1).strip() if name else message.text
            values.update(ZVCARDSTRING=message.vcard, ZVCARDNAME=title, ZMOVIEDURATION=1)
        else:
            values.update(
                ZFILESIZE=message.file_size or 0, ZMOVIEDURATION=message.duration or 0, ZVCARDSTRING=message.mime_type,
                ZTITLE=message.text)
            if message.kind == DOCUMENT:
                values["ZAUTHORNAME"] = document_name(message)
                if message.text == values["ZAUTHORNAME"]:
                    values["ZTITLE"] = None
            if message.kind == AUDIO:
                values["ZMEDIAORIGIN"] = int(message.voice)
            size = (message.width, message.height) if message.width and message.height else None
            source = media.find(message.file_path, message.file_size)
            if source is None and message.standard_copy:
                path, length, width, height = message.standard_copy
                source = media.find(path, length)
                size = (width, height) if width and height else None
            if source is None:
                self.report.media_missing += 1
            else:
                # A restore never deletes files, so a stable name lets a repeated conversion
                # overwrite its own media instead of leaving unused copies on the phone.
                name = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{folder}/{message.key_id}/{message.from_me}"))
                stem = f"Media/{folder}/{name[0]}/{name[1]}/{name}"
                extension = source.suffix.lower()
                path = stem + (extension if SAFE_EXTENSION.fullmatch(extension) else ".bin")
                checksum = hashlib.sha256()
                with source.open("rb") as stream:
                    while block := stream.read(1 << 20):
                        checksum.update(block)
                values.update(ZMEDIALOCALPATH=path, ZFILESIZE=source.stat().st_size,
                              ZVCARDNAME=base64.b64encode(checksum.digest()).decode())
                # The database path is relative to the backup's Message folder.
                self.store_media("Message/" + path, source)
                self.report.media_added += 1
                if message.kind == IMAGE:
                    thumbnail = self.scratch / "thumbnail.jpg"
                    measured = make_thumbnail(source, thumbnail)
                    if measured:
                        size = size or measured
                        self.store_media(f"Message/{stem}.thumb", thumbnail)
                        values["ZXMPPTHUMBPATH"] = stem + ".thumb"
            if size and message.kind in (IMAGE, VIDEO, VIDEO_NOTE, GIF, STICKER):
                values.update(ZLATITUDE=size[1], ZLONGITUDE=size[0])
        base = self._base_values(
            "ZWAMEDIAITEM", f"ZMESSAGE IN (SELECT Z_PK FROM ZWAMESSAGE WHERE ZMESSAGETYPE = {kind})")
        return self._insert("ZWAMEDIAITEM", base, values)

    def _finish_session(self, session: int) -> None:
        """Renumber messages chronologically and refresh the chat list entry."""
        rows = self.conn.execute(
            "SELECT Z_PK, ZMESSAGEDATE, ZSORT FROM ZWAMESSAGE WHERE ZCHATSESSION = ? "
            "ORDER BY ZSORT IS NULL, ZSORT, ZMESSAGEDATE, Z_PK", (session,)).fetchall()
        ordered, latest = [], float("-inf")
        for position, row in enumerate(rows):
            moment = row["ZMESSAGEDATE"] if row["ZMESSAGEDATE"] is not None else latest
            if row["ZSORT"] is not None:
                # Keep WhatsApp's own order even where its timestamps go backwards.
                latest = moment = max(latest, moment)
            ordered.append((moment, position, row["Z_PK"]))
        ordered.sort()
        self.conn.executemany(
            "UPDATE ZWAMESSAGE SET ZSORT = ? WHERE Z_PK = ?",
            [(number, item[2]) for number, item in enumerate(ordered, 1)])

        current = self.conn.execute("SELECT * FROM ZWACHATSESSION WHERE Z_PK = ?", (session,)).fetchone()
        # WhatsApp gives its next message this position; groups stay invisible when it is off.
        values = {"ZREMOVED": 0, "ZMESSAGECOUNTER": len(ordered) + 1}
        if EPOCH in self.columns["ZWACHATSESSION"] and current[EPOCH]:
            # The epoch is the position of one particular notice, which may just have moved.
            notice = next((row["Z_PK"] for row in rows if row["ZSORT"] == current[EPOCH]), None)
            if notice is not None:
                values[EPOCH] = next(number for number, item in enumerate(ordered, 1) if item[2] == notice)
        moment, _, newest = ordered[-1]
        last = current["ZLASTMESSAGE"]
        dangling = all(item[2] != last for item in ordered)
        if dangling or newest != last and moment >= (current["ZLASTMESSAGEDATE"] or float("-inf")):
            values.update(ZLASTMESSAGE=newest, ZLASTMESSAGEDATE=moment, ZLASTMESSAGETEXT=None)
            last = newest
        # The inverse of ZLASTMESSAGE: set on that one message only.
        self.conn.execute("UPDATE ZWAMESSAGE SET ZLASTSESSION = NULL WHERE ZLASTSESSION = ?", (session,))
        self._update("ZWAMESSAGE", last, {"ZLASTSESSION": session})
        self.touched.add(session)
        self._update("ZWACHATSESSION", session, values)

    def finish(self) -> None:
        """Check consistency, restore triggers and close.

        :raises ConversionError: if the merged database fails any check.
        """
        checks = {
            "messages without a chat":
                "SELECT COUNT(*) FROM ZWAMESSAGE m LEFT JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION "
                "WHERE s.Z_PK IS NULL",
            "broken media links":
                "SELECT COUNT(*) FROM ZWAMESSAGE m LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM "
                "WHERE m.ZMEDIAITEM IS NOT NULL AND (i.Z_PK IS NULL OR i.ZMESSAGE IS NOT m.Z_PK)",
            "broken group senders":
                "SELECT COUNT(*) FROM ZWAMESSAGE m LEFT JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER "
                "WHERE m.ZGROUPMEMBER IS NOT NULL AND (g.Z_PK IS NULL OR g.ZCHATSESSION IS NOT m.ZCHATSESSION)",
        }
        # Only rows added here are checked: WhatsApp's own data may already contain oddities.
        problems = [f"{count} {name}" for name, sql in checks.items()
                    if (count := self._scalar(f"{sql} AND m.Z_PK > ?", (self.last_native_message,)))]
        for session in self.touched:
            total, distinct, highest = self.conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT ZSORT), MAX(ZSORT) FROM ZWAMESSAGE WHERE ZCHATSESSION = ?",
                (session,)).fetchone()
            counter, last = self.conn.execute(
                "SELECT ZMESSAGECOUNTER, ZLASTMESSAGE FROM ZWACHATSESSION WHERE Z_PK = ?", (session,)).fetchone()
            marked = [row[0] for row in self.conn.execute(
                "SELECT Z_PK FROM ZWAMESSAGE WHERE ZLASTSESSION = ?", (session,))]
            if total != distinct or counter != highest + 1 or marked != [last]:
                problems.append("inconsistent message order in a chat")
        if self._scalar("SELECT COUNT(*) FROM ZWAMESSAGE") != self.original_messages + self.report.messages_added:
            problems.append("unexpected number of messages")
        for trigger in self.triggers:
            self.conn.execute(trigger["sql"])
        self.conn.commit()
        integrity = self._scalar("PRAGMA integrity_check")
        if integrity != "ok":
            problems.append(f"integrity check: {integrity}")
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.close()
        if problems:
            raise ConversionError("The converted database failed its checks: " + "; ".join(problems))

    def close(self) -> None:
        self.conn.close()


def read_iphone_lids(paths: list[Path]) -> dict[str, str]:
    """Read phone-to-LID pairs from the iPhone's LID.sqlite and ContactsV2.sqlite, when present."""
    pairs: dict[str, str] = {}
    for path in paths:
        conn = sqlite3.connect(path)
        try:
            tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            for table in tables:
                columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
                lid = next((name for name in ("ZLID", "ZIDENTIFIER") if name in columns), None)
                phone = next((name for name in ("ZWHATSAPPID", "ZPHONENUMBER") if name in columns), None)
                if not lid or not phone:
                    continue
                for lid_value, phone_value in conn.execute(f'SELECT {lid}, {phone} FROM "{table}"'):
                    digits = re.sub(r"\D", "", str(phone_value or "").split("@")[0])
                    if digits and str(lid_value or "").endswith("@lid"):
                        pairs[f"{digits}@s.whatsapp.net"] = lid_value
        except sqlite3.DatabaseError as exc:
            raise ConversionError(f"Could not read {path.name} from the iPhone backup: {exc}") from exc
        finally:
            conn.close()
    return pairs
