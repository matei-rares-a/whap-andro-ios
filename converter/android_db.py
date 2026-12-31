"""Read chats and messages from a decrypted Android `msgstore.db`."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import ConversionError

TEXT, IMAGE, VIDEO, AUDIO, CONTACT, LOCATION, DOCUMENT, GIF, STICKER, VIDEO_NOTE = (
    "text", "image", "video", "audio", "contact", "location", "document", "gif", "sticker", "video note")
MEDIA_KINDS = frozenset({IMAGE, VIDEO, AUDIO, DOCUMENT, GIF, STICKER, VIDEO_NOTE})

ANDROID_KINDS = {
    0: TEXT, 1: IMAGE, 2: AUDIO, 3: VIDEO, 4: CONTACT, 5: LOCATION,
    9: DOCUMENT, 13: GIF, 14: CONTACT, 16: LOCATION, 20: STICKER, 28: VIDEO_NOTE, 81: VIDEO_NOTE,
}
SKIPPED_NAMES = {
    7: "system messages", 8: "system messages", 24: "system messages", 10: "missed calls", 15: "deleted messages", 42: "view-once photos",
    43: "view-once videos", 64: "deleted messages", 66: "polls", 90: "calls",
}
# Rows of these types can carry internal text that was never a chat message.
NEVER_AS_TEXT = frozenset(SKIPPED_NAMES) - {66}
# Links from a standard photo or video to the HD copy WhatsApp sent as a second message.
HD_LINKS = (7, 12)
IGNORED_CHATS = ("@broadcast", "@newsletter", "@bot", "@status_me")


@dataclass
class Member:
    jid: str
    is_admin: bool = False


@dataclass
class Chat:
    jid: str
    row_ids: list[int]
    lid: str | None = None
    name: str | None = None
    is_group: bool = False
    archived: bool = False
    created_ms: int | None = None
    members: list[Member] = field(default_factory=list)


@dataclass
class Message:
    key_id: str
    from_me: bool
    timestamp_ms: int
    kind: str
    text: str | None = None
    sender: str | None = None
    starred: bool = False
    file_path: str | None = None
    file_size: int | None = None
    mime_type: str | None = None
    file_name: str | None = None
    duration: int | None = None
    width: int | None = None
    height: int | None = None
    standard_copy: tuple | None = None  # path, size, width and height of the non-HD file
    voice: bool = False
    latitude: float | None = None
    longitude: float | None = None
    place: str | None = None
    vcard: str | None = None


class AndroidDatabase:
    """Read-only view over the modern (`message` table) Android schema.

    :param path: decrypted msgstore.db.
    :param contacts: optional map from phone digits to display name.
    """

    def __init__(self, path: Path, contacts: dict[str, str] | None = None):
        self.contacts = contacts or {}
        self._by_suffix = {digits[-9:]: name for digits, name in self.contacts.items() if len(digits) >= 9}
        self.skipped: Counter[str] = Counter()
        self.conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        try:
            self.columns = {
                name: {row[1] for row in self.conn.execute(f'PRAGMA table_info("{name}")')}
                for (name,) in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
        except sqlite3.DatabaseError as exc:
            self.conn.close()
            raise ConversionError("The Android file is not a readable SQLite database.") from exc
        if not {"message", "chat", "jid"} <= self.columns.keys():
            self.conn.close()
            raise ConversionError(
                "Unsupported Android database. Update WhatsApp on Android, create a new backup and try again.")
        self.lid_to_phone = self._read_lid_map()
        self.hd_copies = self._read_hd_copies()
        self.phone_to_lid = {phone: lid for lid, phone in self.lid_to_phone.items()}
        self.hd_media = self._hd_media()
        self.lid_names = self._read_lid_names()

    def close(self) -> None:
        self.conn.close()

    def _pick(self, table: str, column: str) -> str:
        return f"{table}.{column}" if column in self.columns.get(table, ()) else "NULL"

    def _read_lid_map(self) -> dict[str, str]:
        if not {"lid_row_id", "jid_row_id"} <= self.columns.get("jid_map", set()):
            return {}
        rows = self.conn.execute(
            "SELECT lid.raw_string, phone.raw_string FROM jid_map "
            "JOIN jid lid ON lid._id = jid_map.lid_row_id JOIN jid phone ON phone._id = jid_map.jid_row_id")
        return {lid: phone for lid, phone in rows
                if (lid or "").endswith("@lid") and (phone or "").endswith("@s.whatsapp.net")}

    def _read_hd_copies(self) -> dict[int, int]:
        """Map each HD copy's row to the standard message it belongs to."""
        if not {"parent_message_row_id", "child_message_row_id", "association_type"} <= self.columns.get(
                "message_association", set()):
            return {}
        return dict(self.conn.execute(
            "SELECT child_message_row_id, parent_message_row_id FROM message_association a "
            "JOIN message p ON p._id = a.parent_message_row_id "
            "JOIN message c ON c._id = a.child_message_row_id "
            "AND c.chat_row_id = p.chat_row_id AND c.message_type = p.message_type "
            f"WHERE association_type IN {HD_LINKS} AND child_message_row_id <> parent_message_row_id"))

    def _read_lid_names(self) -> dict[str, str]:
        """Read the names WhatsApp shows for people whose number it does not reveal."""
        columns = self.columns.get("lid_display_name", set())
        key = next((name for name in ("lid_row_id", "jid_row_id") if name in columns), None)
        if key is None or "display_name" not in columns:
            return {}
        return {self.phone_jid(jid): name for jid, name in self.conn.execute(
            f"SELECT jid.raw_string, display_name FROM lid_display_name n JOIN jid ON jid._id = n.{key}")
            if "@" in (jid or "") and name}

    def _hd_media(self) -> dict[int, sqlite3.Row]:
        """Return downloaded HD files by the row of the standard message."""
        if not self.hd_copies or "file_path" not in self.columns.get("message_media", ()):
            return {}
        return {self.hd_copies[row["message_row_id"]]: row for row in self.conn.execute(
            f"SELECT message_row_id, file_path, {self._pick('message_media', 'file_size')} AS file_size, "
            f"{self._pick('message_media', 'width')} AS width, {self._pick('message_media', 'height')} AS height "
            "FROM message_media WHERE file_path IS NOT NULL") if row["message_row_id"] in self.hd_copies}

    def phone_jid(self, jid: str) -> str:
        """Return the phone-number identity for a JID when Android knows it."""
        # Linked devices appear as user:device@server or user.agent:device@server.
        user, _, server = jid.partition("@")
        jid = f"{re.split(r'[.:]', user)[0]}@{server}"
        return self.lid_to_phone.get(jid, jid)

    def contact_name(self, jid: str) -> str | None:
        """Return the address-book name, or the name WhatsApp shows for a hidden number."""
        user, _, server = jid.partition("@")
        if server != "s.whatsapp.net":
            return self.lid_names.get(jid)
        return self.contacts.get(user) or self._by_suffix.get(user[-9:]) or self.lid_names.get(jid)

    def chats(self) -> list[Chat]:
        """Return all one-to-one and group chats, joining a contact's phone and LID chats."""
        found: dict[str, Chat] = {}
        rows = self.conn.execute(
            f"SELECT chat._id AS id, jid.raw_string AS jid, {self._pick('chat', 'subject')} AS subject, "
            f"{self._pick('chat', 'archived')} AS archived, {self._pick('chat', 'created_timestamp')} AS created "
            "FROM chat JOIN jid ON jid._id = chat.jid_row_id ORDER BY chat._id")
        for row in rows:
            raw = row["jid"] or ""
            if not raw.endswith(("@s.whatsapp.net", "@lid", "@g.us")):
                if "@" in raw and not raw.endswith(IGNORED_CHATS):
                    self.skipped["chats of an unknown kind"] += 1
                continue
            is_group = raw.endswith("@g.us")
            jid = raw if is_group else self.phone_jid(raw)
            if jid in found:
                found[jid].row_ids.append(row["id"])
                continue
            lid = None if is_group else (raw if raw.endswith("@lid") else self.phone_to_lid.get(jid))
            found[jid] = Chat(
                jid=jid, row_ids=[row["id"]], lid=lid, is_group=is_group,
                name=row["subject"] if is_group else self.contact_name(jid),
                archived=bool(row["archived"]), created_ms=row["created"] or None)
        self._add_members(found)
        return list(found.values())

    def _add_members(self, chats: dict[str, Chat]) -> None:
        if not {"group_jid_row_id", "user_jid_row_id"} <= self.columns.get("group_participant_user", set()):
            return
        rows = self.conn.execute(
            f"SELECT g.raw_string AS grp, u.raw_string AS usr, {self._pick('group_participant_user', 'rank')} AS rank "
            "FROM group_participant_user JOIN jid g ON g._id = group_jid_row_id JOIN jid u ON u._id = user_jid_row_id")
        for row in rows:
            if row["grp"] in chats and "@" in (row["usr"] or ""):
                chats[row["grp"]].members.append(Member(self.phone_jid(row["usr"]), bool(row["rank"])))

    def messages(self, chat: Chat) -> Iterator[Message]:
        """Yield the chat's convertible messages, oldest first, counting what is skipped."""
        media = {name: self._pick("message_media", name) for name in (
            "file_path", "file_size", "mime_type", "media_name", "media_duration", "width", "height", "media_caption")}
        place = {name: self._pick("message_location", name) for name in ("latitude", "longitude", "place_name")}
        extra = ", ".join(f"{expression} AS {name}" for name, expression in {**media, **place}.items())
        joins = "".join(
            f" LEFT JOIN {table} ON {table}.message_row_id = message._id"
            for table in ("message_media", "message_location") if table in self.columns)
        vcard, cards = "NULL", "0"
        if {"vcard", "message_row_id"} <= self.columns.get("message_vcard", set()):
            vcard = "(SELECT vcard FROM message_vcard v WHERE v.message_row_id = message._id ORDER BY v._id LIMIT 1)"
            cards = "(SELECT COUNT(*) FROM message_vcard v WHERE v.message_row_id = message._id)"
        marks = ",".join("?" for _ in chat.row_ids)
        rows = self.conn.execute(
            "SELECT message._id AS row_id, message.key_id, message.from_me, message.timestamp, message.message_type, message.text_data, "
            f"{self._pick('message', 'starred')} AS starred, sender.raw_string AS sender, {vcard} AS vcard, {cards} AS cards, {extra} "
            f"FROM message LEFT JOIN jid sender ON sender._id = message.sender_jid_row_id{joins} "
            f"WHERE message.chat_row_id IN ({marks}) ORDER BY message.timestamp, message._id", chat.row_ids)
        for row in rows:
            if row["row_id"] in self.hd_copies:
                continue
            if not row["key_id"] or (row["timestamp"] or 0) <= 0:
                continue
            number = row["message_type"] or 0
            kind = ANDROID_KINDS.get(number)
            text = row["text_data"] or None
            if kind is None and text and number not in NEVER_AS_TEXT:
                kind = TEXT
            if kind is None or (kind == TEXT and not text):
                self.skipped[SKIPPED_NAMES.get(number, f"unsupported messages (Android type {number})")] += 1
                continue
            if kind == CONTACT and not row["vcard"]:
                kind, text = TEXT, text or "[Contact]"
            if kind == LOCATION and row["latitude"] is None:
                kind, text = TEXT, text or "[Location]"
            if kind == CONTACT and row["cards"] > 1:
                self.skipped["extra contacts in one shared list"] += row["cards"] - 1
            sender = row["sender"] if "@" in (row["sender"] or "") and not row["from_me"] else None
            file = self.hd_media.get(row["row_id"], row)
            voice = kind == AUDIO and (
                "opus" in (row["mime_type"] or "").lower() or "WhatsApp Voice Notes" in (row["file_path"] or ""))
            yield Message(
                key_id=row["key_id"], from_me=bool(row["from_me"]), timestamp_ms=row["timestamp"], kind=kind,
                text=text or row["media_caption"], sender=self.phone_jid(sender) if sender else None,
                starred=bool(row["starred"]), file_path=file["file_path"], file_size=file["file_size"],
                mime_type=row["mime_type"], file_name=row["media_name"], duration=row["media_duration"],
                width=file["width"], height=file["height"],
                standard_copy=None if file is row else tuple(
                    row[name] for name in ("file_path", "file_size", "width", "height")),
                voice=voice, latitude=row["latitude"], longitude=row["longitude"],
                place=row["place_name"], vcard=row["vcard"])
