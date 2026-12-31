"""Decrypt WhatsApp `msgstore.db.crypt15` backups with the user's own 64-digit key.

File layout: length-prefixed protobuf header (contains a 16-byte IV), AES-256-GCM
ciphertext, 16-byte GCM tag and, in single-file backups, an MD5 of everything before it.
The plaintext is a zlib stream holding a SQLite database.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import zlib
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from . import ConversionError

SQLITE_MAGIC = b"SQLite format 3\x00"
CHUNK = 1 << 20
TAG_LEN = 16
MD5_LEN = 16
WRONG_KEY = (
    "The key does not open this backup. Use the 64-digit end-to-end encryption key and a backup "
    "created after that key was enabled."
)


def parse_key(text: str) -> bytes:
    """Turn the 64 hex digits shown by WhatsApp into the 32-byte root key.

    :raises ConversionError: if the text is not exactly 64 hex digits.
    """
    digits = re.sub(r"[\s:-]", "", text)
    if not re.fullmatch(r"[0-9a-fA-F]{64}", digits):
        raise ConversionError("The backup key must have exactly 64 characters (digits and letters a-f).")
    return bytes.fromhex(digits)


def derive_backup_key(root_key: bytes) -> bytes:
    """Derive the AES key used for backups from the root key (HKDF-style, SHA-256)."""
    intermediate = hmac.new(bytes(32), root_key, hashlib.sha256).digest()
    return hmac.new(intermediate, b"backup encryption\x01", hashlib.sha256).digest()


def _layouts(head: bytes) -> list[tuple[int, bytes]]:
    """Return every plausible (ciphertext offset, IV) pair described by the header."""
    if not head:
        return []
    sizes = {(head[0], 1)}
    if head[0] & 0x80 and len(head) > 1:
        sizes.add(((head[0] & 0x7F) | (head[1] << 7), 2))
    found = []
    for size, prefix in sorted(sizes):
        for flag in (0, 1):
            if flag and head[prefix:prefix + 1] != b"\x01":
                continue
            start = prefix + flag
            header = head[start:start + size]
            if len(header) != size:
                continue
            for match in re.finditer(rb"(?=\x0a\x10(.{16}))", header, re.DOTALL):
                found.append((start + size, match.group(1)))
    return found


def _has_md5_trailer(source: Path, size: int) -> bool:
    digest = hashlib.md5(usedforsecurity=False)
    with source.open("rb") as stream:
        remaining = size - MD5_LEN
        while remaining > 0:
            block = stream.read(min(CHUNK, remaining))
            digest.update(block)
            remaining -= len(block)
        return stream.read(MD5_LEN) == digest.digest()


def decrypt_backup(source: Path, target: Path, root_key: bytes) -> None:
    """Decrypt and decompress a crypt15 backup, verifying its authentication tag.

    :param source: the encrypted backup; never modified.
    :param target: where the SQLite database is written, only after verification.
    :raises ConversionError: if the format is unknown, the key is wrong or data is damaged.
    """
    size = source.stat().st_size
    with source.open("rb") as stream:
        head = stream.read(4096)
    layouts = _layouts(head)
    if not layouts:
        raise ConversionError("This file does not look like a msgstore.db.crypt15 backup.")

    key = derive_backup_key(root_key)
    chosen = None
    for offset, iv in layouts:
        probe = Cipher(algorithms.AES(key), modes.GCM(iv)).decryptor().update(head[offset:offset + 16])
        is_zlib = probe[:1] == b"\x78" and int.from_bytes(probe[:2], "big") % 31 == 0
        if is_zlib or probe == SQLITE_MAGIC:
            chosen = (offset, iv, is_zlib)
            break
    if chosen is None:
        raise ConversionError(WRONG_KEY)

    offset, iv, is_zlib = chosen
    tag_at = size - TAG_LEN - (MD5_LEN if _has_md5_trailer(source, size) else 0)
    partial = target.with_name(target.name + ".part")
    try:
        with source.open("rb") as stream, partial.open("wb") as out:
            stream.seek(tag_at)
            tag = stream.read(TAG_LEN)
            stream.seek(offset)
            decryptor = Cipher(algorithms.AES(key), modes.GCM(iv, tag)).decryptor()
            inflater = zlib.decompressobj() if is_zlib else None
            remaining = tag_at - offset
            while remaining > 0:
                block = stream.read(min(CHUNK, remaining))
                remaining -= len(block)
                plain = decryptor.update(block)
                out.write(inflater.decompress(plain) if inflater else plain)
            decryptor.finalize()
            if inflater:
                out.write(inflater.flush())
                if not inflater.eof:
                    raise ConversionError("The Android backup is incomplete. Copy it from the phone again.")
        with partial.open("rb") as stream:
            if stream.read(16) != SQLITE_MAGIC:
                raise ConversionError("The backup was decrypted but does not contain a SQLite database.")
        os.replace(partial, target)
    except (InvalidTag, zlib.error) as exc:
        raise ConversionError("The Android backup is damaged or incomplete. Copy it from the phone again.") from exc
    finally:
        partial.unlink(missing_ok=True)
