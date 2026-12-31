"""End-to-end tests on synthetic Android and iPhone data."""

import hashlib
import os
import plistlib
import sqlite3
import struct
import sys
import zlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.keywrap import aes_key_wrap
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from converter import ConversionError
from converter.android_pull import parse_contacts
from converter.crypt15 import decrypt_backup, derive_backup_key, parse_key
from converter.ios_backup import CHAT_DB, DOMAIN, WhatsAppBackup, file_id
from converter.pipeline import PREFERENCES, check_android, convert

KEY = "0123456789abcdef" * 4
PASSWORD = "secret"
ALICE, ALICE_LID = "40700000001@s.whatsapp.net", "111@lid"
BOB = "40700000002@s.whatsapp.net"
GROUP = "123-456@g.us"
ME = "40700000009@s.whatsapp.net"
T0 = 1_700_000_000_000
APPLE = 978_307_200
EMPTY_DB = b""  # SQLite treats an empty file as an empty database.


def encrypt_crypt15(plain: bytes, md5: bool = True) -> bytes:
    iv = bytes(range(16))
    header = b"\x08\x01\x1a\x12\x0a\x10" + iv
    body = bytes([len(header)]) + b"\x01" + header
    body += AESGCM(derive_backup_key(parse_key(KEY))).encrypt(iv, zlib.compress(plain), None)
    return body + (hashlib.md5(body).digest() if md5 else b"")


def android_db(path: Path) -> bytes:
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE jid (_id INTEGER PRIMARY KEY, raw_string TEXT);
        CREATE TABLE jid_map (lid_row_id INTEGER, jid_row_id INTEGER);
        CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid_row_id INTEGER, subject TEXT, archived INTEGER,
                           created_timestamp INTEGER);
        CREATE TABLE message (_id INTEGER PRIMARY KEY, chat_row_id INTEGER, from_me INTEGER, key_id TEXT,
            sender_jid_row_id INTEGER, timestamp INTEGER, message_type INTEGER, text_data TEXT, starred INTEGER);
        CREATE TABLE message_media (message_row_id INTEGER PRIMARY KEY, file_path TEXT, file_size INTEGER,
            mime_type TEXT, media_name TEXT, media_duration INTEGER, width INTEGER, height INTEGER, media_caption TEXT);
        CREATE TABLE group_participant_user (_id INTEGER PRIMARY KEY, group_jid_row_id INTEGER,
            user_jid_row_id INTEGER, rank INTEGER);
    """)
    conn.executemany("INSERT INTO jid VALUES (?, ?)", [
        (1, ALICE), (2, ALICE_LID), (3, BOB), (4, GROUP), (5, "status@broadcast")])
    conn.execute("INSERT INTO jid_map VALUES (2, 1)")
    conn.executemany("INSERT INTO chat VALUES (?, ?, ?, 0, ?)", [
        (1, 1, None, None), (2, 2, None, None), (3, 3, None, None), (4, 4, "Family", T0), (5, 5, None, None)])
    conn.executemany("INSERT INTO message VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)", [
        (1, 1, 0, "OLD", None, T0, 0, "oldest"),
        (2, 1, 1, "NATIVE1", None, T0 + 5000, 0, "already on the iphone"),
        (3, 2, 0, "VIALID", None, T0 + 6000, 0, "same person, other identity"),
        (4, 1, 0, "PHOTO", None, T0 + 1000, 1, None),
        (5, 1, 0, "ESCAPE", None, T0 + 2000, 9, None),
        (6, 3, 1, "BOB1", None, T0, 0, "new chat ăîș 😀"),
        (7, 4, 0, "GROUP1", 2, T0 + 3000, 0, "from alice"),
        (8, 4, 0, "GROUP2", 3, T0 + 4000, 0, "from bob"),
        (9, 1, 0, "SYSTEM", None, T0, 7, "internal"),
        (10, 5, 0, "STATUS", 1, T0, 0, "status")])
    conn.executemany("INSERT INTO message_media VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?)", [
        (4, "Media/WhatsApp Images/pic.jpg", None, "image/jpeg", None, 40, 20, "caption"),
        (5, "../outside.txt", 6, "text/plain", "outside.txt", None, None, None)])
    conn.executemany("INSERT INTO group_participant_user VALUES (?, 4, ?, ?)", [(1, 2, 1), (2, 3, 0)])
    conn.commit()
    conn.close()
    return path.read_bytes()


def iphone_db(path: Path) -> sqlite3.Connection:
    """Create a small ChatStorage.sqlite whose newest message is still in the write-ahead log."""
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.executescript("""
        CREATE TABLE Z_PRIMARYKEY (Z_ENT INTEGER PRIMARY KEY, Z_NAME VARCHAR, Z_SUPER INTEGER, Z_MAX INTEGER);
        CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZARCHIVED INTEGER,
            ZFLAGS INTEGER, ZHIDDEN INTEGER, ZMESSAGECOUNTER INTEGER, ZREMOVED INTEGER, ZSESSIONTYPE INTEGER,
            ZUNREADCOUNT INTEGER, ZGROUPINFO INTEGER, ZLASTMESSAGE INTEGER, ZLASTMESSAGEDATE TIMESTAMP,
            ZCONTACTIDENTIFIER VARCHAR, ZCONTACTJID VARCHAR, ZLASTMESSAGETEXT VARCHAR, ZPARTNERNAME VARCHAR);
        CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZFLAGS INTEGER,
            ZISFROMME INTEGER, ZMESSAGESTATUS INTEGER, ZMESSAGETYPE INTEGER, ZSORT INTEGER, ZSTARRED INTEGER,
            ZCHATSESSION INTEGER, ZGROUPMEMBER INTEGER, ZLASTSESSION INTEGER, ZMEDIAITEM INTEGER,
            ZMESSAGEDATE TIMESTAMP, ZSENTDATE TIMESTAMP, ZFROMJID VARCHAR, ZMEDIASECTIONID VARCHAR,
            ZPUSHNAME VARCHAR, ZSTANZAID VARCHAR, ZTEXT VARCHAR, ZTOJID VARCHAR);
        CREATE TABLE ZWAMEDIAITEM (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZFILESIZE INTEGER,
            ZMOVIEDURATION INTEGER, ZMESSAGE INTEGER, ZLATITUDE FLOAT, ZLONGITUDE FLOAT, ZMEDIALOCALPATH VARCHAR,
            ZTITLE VARCHAR, ZVCARDNAME VARCHAR, ZVCARDSTRING VARCHAR, ZXMPPTHUMBPATH VARCHAR);
        CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZISACTIVE INTEGER,
            ZISADMIN INTEGER, ZCHATSESSION INTEGER, ZCONTACTNAME VARCHAR, ZMEMBERJID VARCHAR);
        CREATE TABLE ZWAGROUPINFO (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZCHATSESSION INTEGER,
            ZCREATIONDATE TIMESTAMP);
        CREATE TRIGGER ios_only AFTER INSERT ON ZWAMESSAGE BEGIN SELECT ios_function(NEW.Z_PK); END;
    """)
    conn.executemany("INSERT INTO Z_PRIMARYKEY VALUES (?, ?, 0, ?)", [
        (1, "WAChatSession", 1), (2, "WAMessage", 0), (3, "WAMediaItem", 0), (4, "WAGroupMember", 0),
        (5, "WAGroupInfo", 0)])
    conn.execute("INSERT INTO ZWACHATSESSION VALUES (1, 1, 1, 0, 272, 0, 2, 0, 0, 0, NULL, 2, ?, ?, ?, NULL, 'Alice')",
                 (T0 / 1000 + 9 - APPLE, ALICE, ALICE_LID))
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("DROP TRIGGER ios_only")
    for key, stanza, offset in ((1, "NATIVE1", 5), (2, "NATIVE2", 9)):
        moment = T0 / 1000 + offset - APPLE
        conn.execute(
            "INSERT INTO ZWAMESSAGE VALUES (?, 2, 1, 777, 1, 8, 0, ?, 0, 1, NULL, NULL, NULL, ?, ?, NULL, NULL, NULL, ?, "
            "'native', ?)", (key, key, moment, moment, stanza, ALICE_LID))
    conn.execute("UPDATE Z_PRIMARYKEY SET Z_MAX = 2 WHERE Z_ENT = 2")
    conn.execute("CREATE TRIGGER ios_only AFTER INSERT ON ZWAMESSAGE BEGIN SELECT ios_function(NEW.Z_PK); END")
    return conn


def pad(data: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    return padder.update(data) + padder.finalize()


def cbc(key: bytes, data: bytes) -> bytes:
    encryptor = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).encryptor()
    return encryptor.update(data) + encryptor.finalize()


def mbfile(path: str, size: int, inode: int, wrapped: bytes | None, digest: bytes | None) -> bytes:
    uid = plistlib.UID
    root = {"$class": uid(2), "RelativePath": uid(3), "Size": size, "InodeNumber": inode, "ProtectionClass": 3,
            "LastModified": 1, "Birth": 1}
    objects = ["$null", root, {"$classname": "MBFile", "$classes": ["MBFile", "NSObject"]}, path]
    if digest:
        root["Digest"] = uid(len(objects))
        objects.append(digest)
    if wrapped:
        root["EncryptionKey"] = uid(len(objects))
        objects += [{"$class": uid(len(objects) + 1), "NS.data": wrapped},
                    {"$classname": "NSMutableData", "$classes": ["NSMutableData", "NSData", "NSObject"]}]
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": uid(1)},
                           "$objects": objects}, fmt=plistlib.FMT_BINARY)


def iphone_backup(folder: Path, encrypted: bool, setup: str = "", prefix: str = "", extra=()) -> Path:
    backup = folder / "00008030-TEST"
    backup.mkdir(parents=True)
    class_key, manifest_key = os.urandom(32), os.urandom(32)
    info = {"IsEncrypted": encrypted}
    if encrypted:
        first = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), b"d" * 20, 10, 32)
        unlock = hashlib.pbkdf2_hmac("sha1", first, b"s" * 20, 10, 32)
        fields = [(b"VERS", struct.pack(">I", 5)), (b"UUID", b"u" * 16), (b"WRAP", struct.pack(">I", 0)),
                  (b"SALT", b"s" * 20), (b"ITER", struct.pack(">I", 10)), (b"DPIC", struct.pack(">I", 10)),
                  (b"DPSL", b"d" * 20), (b"UUID", b"c" * 16), (b"CLAS", struct.pack(">I", 3)),
                  (b"WRAP", struct.pack(">I", 2)), (b"WPKY", aes_key_wrap(unlock, class_key))]
        info["BackupKeyBag"] = b"".join(tag + struct.pack(">I", len(value)) + value for tag, value in fields)
        info["ManifestKey"] = struct.pack("<I", 3) + aes_key_wrap(class_key, manifest_key)
    (backup / "Manifest.plist").write_bytes(plistlib.dumps(info))

    source = folder / CHAT_DB
    live = iphone_db(source)
    live.executescript(setup)
    files = {CHAT_DB: source.read_bytes(), CHAT_DB + "-wal": Path(f"{source}-wal").read_bytes(),
             CHAT_DB + "-shm": b"shm", "Message/Media/old.jpg": b"old picture"}
    files = {**{prefix + path: data for path, data in files.items()}, "ContactsV2.sqlite": EMPTY_DB, **dict(extra)}
    live.close()
    assert files[prefix + CHAT_DB + "-wal"]

    manifest = folder / "Manifest.db"
    conn = sqlite3.connect(manifest)
    conn.execute("CREATE TABLE Files (fileID TEXT PRIMARY KEY, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    folders = {"", *("/".join(path.split("/")[:depth]) for path in files for depth in range(1, path.count("/") + 1))}
    for number, path in enumerate(sorted(folders)):
        conn.execute("INSERT INTO Files VALUES (?, ?, ?, 2, ?)",
                     (file_id(path), DOMAIN, path, mbfile(path, 0, number + 1, None, None)))
    for number, (path, data) in enumerate(files.items()):
        key = os.urandom(32)
        stored = cbc(key, pad(data)) if encrypted else data
        wrapped = struct.pack("<I", 3) + aes_key_wrap(class_key, key) if encrypted else None
        record = mbfile(path, len(data), number + 100, wrapped, hashlib.sha1(stored).digest())
        conn.execute("INSERT INTO Files VALUES (?, ?, ?, 1, ?)", (file_id(path), DOMAIN, path, record))
        payload = backup / file_id(path)[:2] / file_id(path)
        payload.parent.mkdir(exist_ok=True)
        payload.write_bytes(stored)
    conn.execute("INSERT INTO Files VALUES ('ff', 'HomeDomain', 'Library/private', 1, x'00')")
    conn.commit()
    conn.close()
    data = manifest.read_bytes()
    (backup / "Manifest.db").write_bytes(cbc(manifest_key, pad(data)) if encrypted else data)
    return backup


def tree_hash(folder: Path) -> dict:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def android(tmp_path):
    folder = tmp_path / "android"
    images = folder / "Media" / "WhatsApp Images"
    images.mkdir(parents=True)
    Image.new("RGB", (40, 20), "red").save(images / "pic.jpg")
    (folder / "outside.txt").write_text("secret")
    (folder / "msgstore.db.crypt15").write_bytes(encrypt_crypt15(android_db(tmp_path / "android.db")))
    return folder


def run(android: Path, backup: Path, work: Path, **changes):
    options = {"key": KEY, "password": PASSWORD, "media": android / "Media", **changes}
    return convert(android / "msgstore.db.crypt15", backup, work, **options)


def stored(backup: WhatsAppBackup, path: str, folder: Path) -> bytes:
    assert backup.extract(path, folder / "stored")
    return (folder / "stored").read_bytes()


def open_result(path: Path, folder: Path, prefix: str = "") -> tuple[WhatsAppBackup, sqlite3.Connection]:
    folder.mkdir()
    backup = WhatsAppBackup(path, folder / "copy", PASSWORD)
    for name in (CHAT_DB, CHAT_DB + "-wal"):
        assert backup.extract(prefix + name, folder / name)
    return backup, sqlite3.connect(folder / CHAT_DB)


@pytest.mark.parametrize("encrypted", [True, False])
def test_full_conversion(tmp_path, android, encrypted):
    source = iphone_backup(tmp_path / "iphone", encrypted)
    before = tree_hash(source)
    result = run(android, source, tmp_path / "work")

    assert tree_hash(source) == before
    assert [path.name for path in (tmp_path / "work").iterdir()] == [result.converted.parent.parent.name]
    report = result.report
    assert (report.messages_added, report.messages_already_present) == (7, 1)
    assert (report.chats_created, report.chats_merged) == (2, 1)
    assert (report.media_added, report.media_missing) == (1, 1)
    assert report.skipped == {"system messages": 1}

    backup, conn = open_result(result.converted, tmp_path / "check")
    try:
        # One conversation for both identities, in time order, after the unsynced log was applied.
        assert [row[0] for row in conn.execute(
            "SELECT ZSTANZAID FROM ZWAMESSAGE WHERE ZCHATSESSION = 1 ORDER BY ZSORT")] == [
            "OLD", "PHOTO", "ESCAPE", "NATIVE1", "VIALID", "NATIVE2"]
        assert conn.execute("SELECT ZLASTMESSAGE, ZMESSAGECOUNTER FROM ZWACHATSESSION WHERE Z_PK = 1").fetchone() == (2, 7)
        assert conn.execute(
            "SELECT m.ZTEXT, m.ZFLAGS, m.ZMESSAGEDATE FROM ZWAMESSAGE m WHERE ZSTANZAID = 'BOB1'").fetchone() == (
            "new chat ăîș 😀", 777, T0 / 1000 - APPLE)
        assert conn.execute(
            "SELECT m.ZSTANZAID, m.ZFROMJID, g.ZMEMBERJID, g.ZISADMIN FROM ZWAMESSAGE m "
            "JOIN ZWAGROUPMEMBER g ON g.Z_PK = m.ZGROUPMEMBER ORDER BY m.ZSORT").fetchall() == [
            ("GROUP1", GROUP, ALICE, 1), ("GROUP2", GROUP, BOB, 0)]
        assert conn.execute("SELECT Z_MAX FROM Z_PRIMARYKEY WHERE Z_NAME = 'WAMessage'").fetchone() == (9,)
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger'").fetchone() == (1,)
        path, thumb, caption = conn.execute(
            "SELECT i.ZMEDIALOCALPATH, i.ZXMPPTHUMBPATH, i.ZTITLE FROM ZWAMEDIAITEM i "
            "JOIN ZWAMESSAGE m ON m.ZMEDIAITEM = i.Z_PK WHERE m.ZSTANZAID = 'PHOTO'").fetchone()
        assert caption == "caption"
        assert backup.extract("Message/" + path, tmp_path / "pic")
        assert (tmp_path / "pic").read_bytes() == (android / "Media/WhatsApp Images/pic.jpg").read_bytes()
        assert backup.has("Message/" + thumb)
        assert stored(backup, CHAT_DB + "-shm", tmp_path) == b""
        # Logs left on the phone must not be replayed over any restored database.
        assert stored(backup, "ContactsV2.sqlite-wal", tmp_path) == bytes(32)
        assert conn.execute("SELECT Z_PK FROM ZWAMESSAGE WHERE ZLASTSESSION = 1").fetchall() == [(2,)]
        assert backup.problems() == []
    finally:
        conn.close()
        backup.discard()

    undo, conn = open_result(result.original, tmp_path / "undo")
    try:
        assert conn.execute("SELECT COUNT(*) FROM ZWAMESSAGE").fetchone() == (2,)
    finally:
        conn.close()
        undo.discard()


def test_group_synced_by_whatsapp(tmp_path, android):
    """The group already exists on the iPhone, with only the notices WhatsApp wrote at registration."""
    created, joined = T0 / 1000 - APPLE, T0 / 1000 + 100 - APPLE
    setup = f"""
        DROP TRIGGER ios_only;
        ALTER TABLE ZWACHATSESSION ADD COLUMN ZIDENTITYVERIFICATIONEPOCH INTEGER;
        INSERT INTO ZWACHATSESSION (Z_PK, Z_ENT, Z_OPT, ZFLAGS, ZMESSAGECOUNTER, ZREMOVED, ZSESSIONTYPE, ZCONTACTJID,
            ZLASTMESSAGE, ZLASTMESSAGEDATE, ZIDENTITYVERIFICATIONEPOCH)
            VALUES (2, 1, 1, 256, 205, 0, 1, '{GROUP}', 4, {joined}, 203);
        INSERT INTO ZWAMESSAGE (Z_PK, Z_ENT, Z_OPT, ZFLAGS, ZISFROMME, ZMESSAGESTATUS, ZMESSAGETYPE, ZSORT, ZSTARRED,
            ZCHATSESSION, ZLASTSESSION, ZMESSAGEDATE, ZSTANZAID) VALUES
            (3, 2, 1, 2, 0, 0, 6, 1, 0, 2, NULL, {created}, 'NOTICE1'),
            (4, 2, 1, 2, 0, 0, 10, 203, 0, 2, 2, {joined}, 'NOTICE2');
    """
    result = run(android, iphone_backup(tmp_path / "iphone", True, setup), tmp_path / "work")
    backup, conn = open_result(result.converted, tmp_path / "check")
    try:
        assert conn.execute("SELECT ZSTANZAID, ZSORT, ZLASTSESSION FROM ZWAMESSAGE WHERE ZCHATSESSION = 2 "
                            "ORDER BY ZSORT").fetchall() == [
            ("NOTICE1", 1, None), ("GROUP1", 2, None), ("GROUP2", 3, None), ("NOTICE2", 4, 2)]
        assert conn.execute("SELECT ZMESSAGECOUNTER, ZLASTMESSAGE, ZIDENTITYVERIFICATIONEPOCH FROM ZWACHATSESSION "
                            "WHERE Z_PK = 2").fetchone() == (5, 4, 4)
    finally:
        conn.close()
        backup.discard()


def test_active_account(tmp_path, android):
    prefix = "data/account-1/"
    preferences = (PREFERENCES, plistlib.dumps({"active-account": "account-1"}))
    source = iphone_backup(tmp_path / "iphone", True, prefix=prefix, extra=[preferences])
    result = run(android, source, tmp_path / "work")
    backup, conn = open_result(result.converted, tmp_path / "check", prefix)
    try:
        assert conn.execute("SELECT COUNT(*) FROM ZWAMESSAGE").fetchone() == (9,)
        path = conn.execute("SELECT ZMEDIALOCALPATH FROM ZWAMEDIAITEM WHERE ZMEDIALOCALPATH IS NOT NULL").fetchone()[0]
        assert backup.has(prefix + "Message/" + path)
        assert not backup.has(CHAT_DB)
    finally:
        conn.close()
        backup.discard()

    unknown = iphone_backup(tmp_path / "unknown", True, prefix=prefix, extra=[(CHAT_DB, EMPTY_DB)])
    with pytest.raises(ConversionError, match="several WhatsApp accounts"):
        run(android, unknown, tmp_path / "work2")


def test_message_details(tmp_path, android):
    """Values that depend on the kind of chat and media."""
    source = tmp_path / "android.db"
    conn = sqlite3.connect(source)
    conn.executescript(f"""
        CREATE TABLE message_association (child_message_row_id INTEGER, parent_message_row_id INTEGER,
                                          association_type INTEGER);
        INSERT INTO message_association VALUES (21, 4, 12), (28, 27, 12);
        CREATE TABLE lid_display_name (lid_row_id INTEGER, display_name TEXT);
        INSERT INTO jid VALUES (6, '222@lid');
        INSERT INTO lid_display_name VALUES (6, 'Hidden Number');
        INSERT INTO chat VALUES (6, 6, NULL, 0, NULL);
        INSERT INTO message VALUES (20, 4, 1, 'MINE', NULL, {T0}, 0, 'mine', 0), (21, 1, 0, 'HD', NULL, {T0}, 1, NULL, 0),
            (22, 3, 0, 'DOC', NULL, {T0}, 9, NULL, 0), (23, 3, 0, 'VOICE', NULL, {T0}, 2, NULL, 0),
            (24, 3, 0, 'NOTE', NULL, {T0}, 81, NULL, 0), (25, 4, 0, 'NOSENDER', NULL, {T0}, 0, 'x', 0),
            (26, 3, 0, 'BOB1', NULL, {T0}, 0, 'same id, other direction', 0),
            (27, 3, 0, 'SMALL', NULL, {T0}, 1, NULL, 0), (28, 3, 0, 'GONE', NULL, {T0}, 1, NULL, 0),
            (29, 3, 0, 'STICKER', NULL, {T0}, 20, NULL, 0), (30, 3, 0, 'SONG', NULL, {T0}, 2, NULL, 0),
            (31, 6, 0, 'HIDDEN', NULL, {T0}, 0, 'hello', 0), (32, 3, 0, 'NOTICE', NULL, {T0}, 8, 'internal', 0);
        INSERT INTO message_media (message_row_id, file_path, mime_type, media_name, media_caption) VALUES
            (21, 'Media/WhatsApp Images/hd.jpg', 'image/jpeg', NULL, NULL),
            (22, 'Media/WhatsApp Documents/a.pdf', 'application/pdf', 'a.pdf', 'read this'),
            (23, 'Media/WhatsApp Voice Notes/202311/v.opus', 'audio/ogg', NULL, NULL),
            (24, 'Media/WhatsApp Video Notes/n.mp4', 'video/mp4', NULL, NULL),
            (27, 'Media/WhatsApp Images/pic.jpg', 'image/jpeg', NULL, NULL),
            (28, 'Media/WhatsApp Images/deleted-hd.jpg', 'image/jpeg', NULL, NULL),
            (29, 'Media/WhatsApp Stickers/s.webp', 'image/webp', NULL, NULL),
            (30, 'Media/WhatsApp Audio/song.mp3', 'audio/mpeg', NULL, NULL);
    """)
    conn.commit()
    conn.close()
    (android / "msgstore.db.crypt15").write_bytes(encrypt_crypt15(source.read_bytes()))
    Image.new("RGB", (80, 40), "blue").save(android / "Media" / "WhatsApp Images" / "hd.jpg")
    setup = f"""
        DROP TRIGGER ios_only;
        ALTER TABLE ZWAMEDIAITEM ADD COLUMN ZAUTHORNAME VARCHAR;
        ALTER TABLE ZWAMEDIAITEM ADD COLUMN ZMEDIAORIGIN INTEGER;
        ALTER TABLE ZWACHATSESSION ADD COLUMN ZPROPERTIES INTEGER;
        CREATE TABLE ZWACHATPROPERTIES (Z_PK INTEGER PRIMARY KEY, Z_ENT INTEGER, Z_OPT INTEGER, ZCHATSESSION INTEGER);
        INSERT INTO Z_PRIMARYKEY VALUES (6, 'WAChatProperties', 0, 1);
        INSERT INTO ZWACHATPROPERTIES VALUES (1, 6, 1, 1);
        UPDATE ZWACHATSESSION SET ZPROPERTIES = 1;
        INSERT INTO ZWACHATSESSION (Z_PK, Z_ENT, Z_OPT, ZSESSIONTYPE, ZCONTACTJID) VALUES (2, 1, 1, 3, '{BOB}');
        UPDATE Z_PRIMARYKEY SET Z_MAX = 2 WHERE Z_ENT = 1;
    """
    iphone = iphone_backup(tmp_path / "iphone", True, setup)
    result = run(android, iphone, tmp_path / "work")
    again = run(android, iphone, tmp_path / "work2")
    assert result.report.skipped == {"system messages": 2, "group messages without a sender": 1}

    backup, conn = open_result(result.converted, tmp_path / "check")
    other, conn2 = open_result(again.converted, tmp_path / "check2")
    try:
        status = "SELECT ZMESSAGESTATUS FROM ZWAMESSAGE WHERE ZSTANZAID = ? AND ZISFROMME = 1"
        assert conn.execute(status, ("MINE",)).fetchone() == (6,)
        assert conn.execute(status, ("BOB1",)).fetchone() == (8,)
        assert conn.execute("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID = 'BOB1'").fetchone() == (2,)
        details = ("SELECT m.ZMESSAGETYPE, m.ZTEXT, m.ZMEDIASECTIONID, i.ZTITLE, i.ZAUTHORNAME, i.ZMEDIAORIGIN "
                   "FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM WHERE m.ZSTANZAID = ?")
        assert conn.execute(details, ("DOC",)).fetchone() == (8, "a.pdf", "doc-2023-11", "read this", "a.pdf", None)
        assert conn.execute(details, ("VOICE",)).fetchone() == (3, None, None, None, None, 1)
        assert conn.execute(details, ("NOTE",)).fetchone()[0] == 54

        assert conn.execute(details, ("STICKER",)).fetchone()[2] is None
        assert conn.execute(details, ("SONG",)).fetchone()[2] == "2023-11"
        # A status list naming the same person is not the conversation, and hidden numbers keep their name.
        assert conn.execute(
            "SELECT s.ZSESSIONTYPE, p.Z_PK IS NOT NULL FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON s.Z_PK = m.ZCHATSESSION "
            "LEFT JOIN ZWACHATPROPERTIES p ON p.Z_PK = s.ZPROPERTIES AND p.ZCHATSESSION = s.Z_PK "
            "WHERE m.ZSTANZAID = 'DOC'").fetchone() == (0, 1)
        assert conn.execute("SELECT ZPARTNERNAME FROM ZWACHATSESSION WHERE ZCONTACTJID = '222@lid'").fetchone() == (
            "Hidden Number",)

        # The HD copy replaces the standard photo instead of becoming a second message.
        assert conn.execute("SELECT COUNT(*) FROM ZWAMESSAGE WHERE ZSTANZAID = 'HD'").fetchone() == (0,)
        photo = ("SELECT i.ZMEDIALOCALPATH FROM ZWAMESSAGE m JOIN ZWAMEDIAITEM i ON i.Z_PK = m.ZMEDIAITEM "
                 "WHERE m.ZSTANZAID = 'PHOTO'")
        path = conn.execute(photo).fetchone()[0]
        assert stored(backup, "Message/" + path, tmp_path) == (android / "Media/WhatsApp Images/hd.jpg").read_bytes()
        # When the HD file is gone from the phone, the standard photo is still used.
        small = conn.execute(photo.replace("PHOTO", "SMALL")).fetchone()[0]
        assert stored(backup, "Message/" + small, tmp_path) == (android / "Media/WhatsApp Images/pic.jpg").read_bytes()
        # Restoring a second conversion must overwrite the same files.
        assert conn2.execute(photo).fetchone()[0] == path
    finally:
        for item in (conn, conn2):
            item.close()
        backup.discard()
        other.discard()


def test_check_android(tmp_path, android):
    work = tmp_path / "work"
    work.mkdir()
    assert "The key works" in check_android(android / "msgstore.db.crypt15", KEY, work)
    with pytest.raises(ConversionError, match="does not open"):
        check_android(android / "msgstore.db.crypt15", "f" * 64, work)
    assert list(work.iterdir()) == []


def test_converting_again_adds_nothing(tmp_path, android):
    first = run(android, iphone_backup(tmp_path / "iphone", True), tmp_path / "work")
    second = run(android, first.converted, tmp_path / "work2")
    assert (second.report.messages_added, second.report.messages_already_present) == (0, 8)


@pytest.mark.parametrize("changes, message", [
    ({"key": "f" * 64}, "does not open"), ({"key": "123"}, "64"), ({"password": "wrong"}, "password is wrong")])
def test_wrong_secret_leaves_nothing_behind(tmp_path, android, changes, message):
    source = iphone_backup(tmp_path / "iphone", True)
    with pytest.raises(ConversionError, match=message):
        run(android, source, tmp_path / "work", **changes)
    assert list((tmp_path / "work").iterdir()) == []


def test_backup_without_md5_and_damaged_backup(tmp_path):
    plain = b"SQLite format 3\x00" + os.urandom(5000)
    source, target = tmp_path / "a.crypt15", tmp_path / "a.db"
    source.write_bytes(encrypt_crypt15(plain, md5=False))
    decrypt_backup(source, target, parse_key(KEY))
    assert target.read_bytes() == plain

    target.unlink()
    source.write_bytes(encrypt_crypt15(plain)[:-100])
    with pytest.raises(ConversionError, match="damaged"):
        decrypt_backup(source, target, parse_key(KEY))
    assert list(tmp_path.iterdir()) == [source]


def test_parse_contacts():
    assert parse_contacts(
        "Row: 0 display_name=Ana, Pop, data1=+40 700 000 001\r\nRow: 1 display_name=NULL, data1=123\n") == {
        "40700000001": "Ana, Pop"}
