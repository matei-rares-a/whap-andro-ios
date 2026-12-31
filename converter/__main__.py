"""Command line for the converter: python -m converter --help"""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import sys
from pathlib import Path

from . import ConversionError
from .android_pull import pull_android
from .ios_backup import is_encrypted
from .iphone_device import backup_iphone, restore_iphone
from .pipeline import convert


def _secret(variable: str, prompt: str) -> str:
    return os.environ.get(variable) or getpass.getpass(prompt)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m converter", description="Unofficial WhatsApp Android to iPhone history converter.",
        epilog="Secrets are prompted for, or read from WA_BACKUP_KEY and IPHONE_BACKUP_PASSWORD.")
    commands = parser.add_subparsers(dest="command", required=True)
    pull = commands.add_parser("pull-android", help="copy the WhatsApp backup and media from Android")
    pull.add_argument("folder", type=Path)
    pull.add_argument("--adb", default=shutil.which("adb"), help="ADB executable (default: from PATH)")
    backup = commands.add_parser("backup-iphone", help="make a full backup of the connected iPhone")
    backup.add_argument("folder", type=Path)
    build = commands.add_parser("convert", help="merge the Android history into a copy of the iPhone backup")
    build.add_argument("android_backup", type=Path, help="msgstore.db.crypt15 or a decrypted msgstore.db")
    build.add_argument("iphone_backup", type=Path, help="iPhone backup folder containing Manifest.db")
    build.add_argument("work", type=Path, help="folder for the result")
    build.add_argument("--media", type=Path, help="Android WhatsApp Media folder")
    build.add_argument("--contacts", type=Path, help="contacts.json from pull-android")
    restore = commands.add_parser("restore-iphone", help="restore a 'converted' or 'original' result to the iPhone")
    restore.add_argument("backup", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "pull-android":
            if not args.adb:
                raise ConversionError("ADB was not found. Install Android Platform Tools or pass --adb.")
            print(pull_android(args.adb, args.folder, print))
        elif args.command == "backup-iphone":
            print(backup_iphone(args.folder, print))
        elif args.command == "convert":
            key = _secret("WA_BACKUP_KEY", "64-digit WhatsApp key: ") if args.android_backup.suffix != ".db" else ""
            password = _secret("IPHONE_BACKUP_PASSWORD", "iPhone backup password: ") \
                if is_encrypted(args.iphone_backup) else ""
            print(convert(args.android_backup, args.iphone_backup, args.work, key=key, password=password,
                          media=args.media, contacts=args.contacts, progress=print).summary())
        else:
            password = _secret("IPHONE_BACKUP_PASSWORD", "iPhone backup password: ") if is_encrypted(args.backup) else ""
            print("This replaces WhatsApp's data on the iPhone and restarts it.")
            if input("Type RESTORE to continue: ") != "RESTORE":
                print("Cancelled.")
                return 1
            restore_iphone(args.backup, password, print)
            print("Restore finished. The iPhone restarts now.")
    except (ConversionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
