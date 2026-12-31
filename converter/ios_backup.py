"""Read an iPhone backup and build a separate one that contains only WhatsApp's shared data.

A backup stores each file under sha1(domain-relativePath). Manifest.db lists the files; each
row holds an NSKeyedArchiver "MBFile" record. In encrypted backups, every file has its own AES
key, wrapped by a class key from the keybag, which the backup password unlocks.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import shutil
import sqlite3
import struct
import time
from pathlib import Path

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap, aes_key_wrap

from . import ConversionError

DOMAIN = "AppDomainGroup-group.net.whatsapp.WhatsApp.shared"
CHAT_DB = "ChatStorage.sqlite"
FILE, FOLDER = 1, 2
CHUNK = 1 << 20
ZERO_IV = bytes(16)


def file_id(relative_path: str, domain: str = DOMAIN) -> str:
    """Return the name under which a backup stores a file."""
    return hashlib.sha1(f"{domain}-{relative_path}".encode(), usedforsecurity=False).hexdigest()


def find_backups() -> list[Path]:
    """Return backups made by iTunes or Apple Devices for this Windows user, newest first."""
    roots = [Path(os.environ[name], *parts) for name, parts in (
        ("APPDATA", ("Apple Computer", "MobileSync", "Backup")),
        ("USERPROFILE", ("Apple", "MobileSync", "Backup"))) if os.environ.get(name)]
    found = [child for root in roots if root.is_dir() for child in root.iterdir() if (child / "Manifest.db").is_file()]
    return sorted(found, key=lambda path: (path / "Manifest.db").stat().st_mtime, reverse=True)


def is_encrypted(backup: Path) -> bool:
    """Tell whether a backup folder needs a password."""
    return bool(_read_manifest_plist(backup).get("IsEncrypted"))


def _read_manifest_plist(backup: Path) -> dict:
    try:
        return plistlib.loads((backup / "Manifest.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException) as exc:
        raise ConversionError(f"Not an iPhone backup folder (Manifest.plist is missing or unreadable): {backup}") from exc


class Keybag:
    """The class keys of an encrypted backup, unlocked with its password."""

    def __init__(self, blob: bytes, password: str):
        header: dict[bytes, bytes] = {}
        classes: list[dict[bytes, bytes]] = []
        position = 0
        while position + 8 <= len(blob):
            tag = blob[position:position + 4]
            length = int.from_bytes(blob[position + 4:position + 8], "big")
            value = blob[position + 8:position + 8 + length]
            position += 8 + length
            if tag == b"UUID" and b"UUID" in header:
                classes.append({})
            (classes[-1] if classes else header)[tag] = value

        def number(tag: bytes) -> int:
            return int.from_bytes(header[tag], "big")

        secret = password.encode()
        if b"DPSL" in header:
            secret = hashlib.pbkdf2_hmac("sha256", secret, header[b"DPSL"], number(b"DPIC"), 32)
        unlock = hashlib.pbkdf2_hmac("sha1", secret, header[b"SALT"], number(b"ITER"), 32)
        self.keys: dict[int, bytes] = {}
        for item in classes:
            if b"WPKY" in item and int.from_bytes(item[b"WRAP"], "big") & 2:
                try:
                    self.keys[int.from_bytes(item[b"CLAS"], "big")] = aes_key_unwrap(unlock, item[b"WPKY"])
                except InvalidUnwrap as exc:
                    raise ConversionError("The iPhone backup password is wrong.") from exc

    def unwrap(self, wrapped: bytes) -> bytes:
        """Unwrap a key prefixed with its little-endian protection class."""
        return aes_key_unwrap(self.keys[struct.unpack("<I", wrapped[:4])[0]], wrapped[4:])

    def wrap(self, protection: int, key: bytes) -> bytes:
        """Wrap a key for a protection class, in the same prefixed form."""
        return struct.pack("<I", protection) + aes_key_wrap(self.keys[protection], key)


class FileRecord:
    """An editable MBFile record from Manifest.db."""

    def __init__(self, blob: bytes):
        self.plist = plistlib.loads(blob)
        self.objects = self.plist["$objects"]
        self.root = self.objects[self.plist["$top"]["root"].data]

    def get(self, name: str):
        value = self.root.get(name)
        if isinstance(value, plistlib.UID):
            value = self.objects[value.data]
        if isinstance(value, dict) and "NS.data" in value:
            value = value["NS.data"]
        return None if value == "$null" else value

    def set_object(self, name: str, value) -> None:
        """Set a referenced value, always through a new object so shared ones stay intact."""
        current = self.root.get(name)
        old = self.objects[current.data] if isinstance(current, plistlib.UID) else None
        if isinstance(old, dict) and "NS.data" in old:
            value = {**old, "NS.data": value}
        self.objects.append(value)
        self.root[name] = plistlib.UID(len(self.objects) - 1)

    def dump(self) -> bytes:
        return plistlib.dumps(self.plist, fmt=plistlib.FMT_BINARY)


def _cbc(key: bytes, encrypt: bool):
    cipher = Cipher(algorithms.AES(key), modes.CBC(ZERO_IV))
    return cipher.encryptor() if encrypt else cipher.decryptor()


class WhatsAppBackup:
    """A WhatsApp-only copy of an iPhone backup that can be read and changed.

    :param source: the original backup folder; it is only ever read.
    :param root: folder that receives `<device id>/...`; that subfolder must not exist yet.
    :param password: backup password, needed only when the backup is encrypted.
    :param keybag: already unlocked keybag, to avoid repeating the slow key derivation.
    """

    def __init__(self, source: Path, root: Path, password: str = "", keybag: Keybag | None = None):
        manifest = _read_manifest_plist(source)
        if not (source / "Manifest.db").is_file():
            raise ConversionError(f"Not a complete iPhone backup (Manifest.db is missing): {source}")
        self.encrypted = bool(manifest.get("IsEncrypted"))
        self.keybag = keybag
        self.manifest_key = b""
        if self.encrypted:
            if keybag is None:
                if not password:
                    raise ConversionError("This iPhone backup is encrypted. Enter its backup password.")
                self.keybag = Keybag(manifest["BackupKeyBag"], password)
            self.manifest_key = self.keybag.unwrap(manifest["ManifestKey"])

        self.path = root / source.name
        if self.path.exists():
            raise ConversionError(f"The output folder already exists: {self.path}")
        self.path.mkdir(parents=True)
        self.plain_manifest = root / f"{source.name}.manifest.tmp"
        self.conn: sqlite3.Connection | None = None
        try:
            self._open(source)
        except BaseException:
            self.discard()
            raise

    def _open(self, source: Path) -> None:
        for name in ("Manifest.plist", "Info.plist", "Status.plist"):
            if (source / name).is_file():
                shutil.copy2(source / name, self.path / name)
        data = (source / "Manifest.db").read_bytes()
        if self.encrypted:
            decryptor = _cbc(self.manifest_key, encrypt=False)
            data = decryptor.update(data) + decryptor.finalize()
        self.padded = self.encrypted and len(data) % 512 != 0
        self.plain_manifest.write_bytes(data[:-data[-1]] if self.padded else data)
        self.conn = sqlite3.connect(self.plain_manifest)
        try:
            self.conn.execute("DELETE FROM Files WHERE domain <> ?", (DOMAIN,))
        except sqlite3.DatabaseError as exc:
            raise ConversionError("The iPhone backup's file list is damaged or in an unknown format.") from exc
        self.conn.commit()
        self.conn.execute("VACUUM")
        self.next_inode = 1_000_000
        for identifier, path, flags, blob in self.conn.execute("SELECT fileID, relativePath, flags, file FROM Files"):
            record = FileRecord(blob) if blob else None
            if record:
                self.next_inode = max(self.next_inode, int(record.get("InodeNumber") or 0) + 1)
            if flags == FILE:
                payload = source / identifier[:2] / identifier
                if payload.is_file():
                    target = self._payload(identifier)
                    target.parent.mkdir(exist_ok=True)
                    shutil.copy2(payload, target)
                elif record and record.get("Size"):
                    raise ConversionError(f"The iPhone backup is incomplete: the data of {path} is missing.")

    def _payload(self, identifier: str) -> Path:
        return self.path / identifier[:2] / identifier

    def _row(self, relative_path: str):
        return self.conn.execute(
            "SELECT fileID, flags, file FROM Files WHERE domain = ? AND relativePath = ?",
            (DOMAIN, relative_path)).fetchone()

    def has(self, relative_path: str) -> bool:
        return self._row(relative_path) is not None

    def extract(self, relative_path: str, target: Path) -> bool:
        """Write a decrypted copy of a file; return False when the backup does not hold it."""
        row = self._row(relative_path)
        if row is None or row[1] != FILE:
            return False
        record = FileRecord(row[2])
        remaining = int(record.get("Size") or 0)
        payload = self._payload(row[0])
        if not remaining or not payload.is_file():
            target.write_bytes(b"")
            return True
        if not self.encrypted:
            shutil.copyfile(payload, target)
            return True
        decryptor = _cbc(self.keybag.unwrap(record.get("EncryptionKey")), encrypt=False)
        with payload.open("rb") as stream, target.open("wb") as out:
            while remaining > 0 and (block := stream.read(CHUNK)):
                plain = decryptor.update(block)[:remaining]
                out.write(plain)
                remaining -= len(plain)
        if remaining:
            raise ConversionError(f"The iPhone backup is damaged: {relative_path} is too short.")
        return True

    def database_paths(self) -> list[str]:
        """Return the paths of all SQLite databases in the backup."""
        return [row[0] for row in self.conn.execute(
            "SELECT relativePath FROM Files WHERE domain = ? AND flags = ? "
            "AND (relativePath LIKE '%.sqlite' OR relativePath LIKE '%.db')", (DOMAIN, FILE))]

    def _template(self, flags: int, folder: str) -> bytes:
        """Pick an existing record to model a new one on, preferably from the same area."""
        row = self.conn.execute(
            "SELECT file FROM Files WHERE domain = ? AND flags = ? AND file IS NOT NULL "
            "ORDER BY relativePath LIKE ? DESC, relativePath = ? DESC LIMIT 1",
            (DOMAIN, flags, folder + "/%", CHAT_DB)).fetchone()
        if row is None:
            raise ConversionError("The iPhone backup has no WhatsApp folder records to model new media on.")
        return row[0]

    def _write_record(self, relative_path: str, flags: int, template: bytes, size: int, inode: int | None,
                      digest: bytes | None, key: bytes | None) -> None:
        record = FileRecord(template)
        if inode is None:
            inode, self.next_inode = self.next_inode, self.next_inode + 1
        now = int(time.time())
        record.root.update(Size=size, InodeNumber=inode)
        for stamp in ("LastModified", "LastStatusChange", "Birth"):
            if stamp in record.root:
                record.root[stamp] = now
        record.set_object("RelativePath", relative_path)
        for name, value in (("Digest", digest), ("EncryptionKey", key)):
            if value is None:
                record.root.pop(name, None)
            else:
                record.set_object(name, value)
        self.conn.execute(
            "INSERT OR REPLACE INTO Files (fileID, domain, relativePath, flags, file) VALUES (?, ?, ?, ?, ?)",
            (file_id(relative_path), DOMAIN, relative_path, flags, record.dump()))

    def put(self, relative_path: str, source: Path) -> None:
        """Add or replace a file, creating its parent folders and encrypting when needed."""
        parts = relative_path.split("/")
        for depth in range(1, len(parts)):
            folder = "/".join(parts[:depth])
            if not self.has(folder):
                self._write_record(folder, FOLDER, self._template(FOLDER, "Message/Media"), 0, None, None, None)

        existing = self._row(relative_path)
        template = existing[2] if existing else self._template(FILE, "Message/Media")
        record = FileRecord(template)
        target = self._payload(file_id(relative_path))
        target.parent.mkdir(exist_ok=True)
        digest = hashlib.sha1(usedforsecurity=False)
        wrapped = encryptor = padder = None
        if self.encrypted:
            key = os.urandom(32)
            wrapped = self.keybag.wrap(int(record.get("ProtectionClass") or 3), key)
            encryptor, padder = _cbc(key, encrypt=True), padding.PKCS7(128).padder()
        size = 0
        with source.open("rb") as stream, target.open("wb") as out:
            while block := stream.read(CHUNK):
                size += len(block)
                if encryptor:
                    block = encryptor.update(padder.update(block))
                digest.update(block)
                out.write(block)
            if encryptor:
                block = encryptor.update(padder.finalize()) + encryptor.finalize()
                digest.update(block)
                out.write(block)
        self._write_record(
            relative_path, FILE, template, size, record.get("InodeNumber") if existing else None,
            digest.digest() if record.get("Digest") is not None else None, wrapped)

    def remove(self, relative_path: str) -> None:
        """Drop a file from this copy of the backup."""
        row = self._row(relative_path)
        if row:
            self.conn.execute("DELETE FROM Files WHERE fileID = ?", (row[0],))
            self._payload(row[0]).unlink(missing_ok=True)

    def problems(self) -> list[str]:
        """Return structural problems that would make a restore fail."""
        found = []
        rows = self.conn.execute("SELECT fileID, relativePath, flags, file FROM Files").fetchall()
        paths = {row[1] for row in rows}
        if "" not in paths:
            found.append("The WhatsApp root folder is missing from the backup.")
        for identifier, path, flags, blob in rows:
            if path and path.rpartition("/")[0] not in paths:
                found.append(f"Missing parent folder for {path}")
            record = FileRecord(blob)
            if identifier != file_id(path) or record.get("RelativePath") != path:
                found.append(f"Inconsistent record for {path}")
            if flags == FILE:
                payload = self._payload(identifier)
                size = int(record.get("Size") or 0)
                actual = payload.stat().st_size if payload.is_file() else 0
                if actual < size:
                    found.append(f"Missing or short data for {path}")
        return found

    def save(self) -> None:
        """Finish the backup: write Manifest.db and remove the decrypted working copy."""
        self.conn.commit()
        self.conn.close()
        self.conn = None
        data = self.plain_manifest.read_bytes()
        if self.encrypted:
            if self.padded:
                padder = padding.PKCS7(128).padder()
                data = padder.update(data) + padder.finalize()
            encryptor = _cbc(self.manifest_key, encrypt=True)
            data = encryptor.update(data) + encryptor.finalize()
        (self.path / "Manifest.db").write_bytes(data)
        self.plain_manifest.unlink()

    def discard(self) -> None:
        """Delete this unfinished copy. The original backup is not affected."""
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        self.plain_manifest.unlink(missing_ok=True)
        shutil.rmtree(self.path, ignore_errors=True)
