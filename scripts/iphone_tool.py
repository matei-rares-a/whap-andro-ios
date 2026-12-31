"""Back up or restore a connected iPhone with pymobiledevice3.

Runs as a separate process so that pymobiledevice3 (GPL-3.0) stays an optional tool the user
installs. The backup password is read from standard input, never from the command line.

Usage: python iphone_tool.py backup FOLDER
       python iphone_tool.py restore FOLDER DEVICE_ID
"""

from __future__ import annotations

import asyncio
import plistlib
import sys
from pathlib import Path


ADVICE = {
    "ConnectionFailedToUsbmuxdError": "Apple's USB driver is not running. Install and open Apple Devices or iTunes.",
    "NoDeviceConnectedError": "No iPhone found. Connect it by USB, unlock it and tap Trust.",
    "DeviceNotFoundError": "The iPhone this backup belongs to is not connected.",
    "NotTrustedError": "The iPhone does not trust this PC. Unlock it and tap Trust.",
    "PairingDialogResponsePendingError": "Unlock the iPhone, tap Trust, then try again.",
    "UserDeniedPairingError": "Trust was refused on the iPhone. Reconnect it and tap Trust.",
    "PasswordRequiredError": "Unlock the iPhone and try again.",
}


def fail(message: str) -> None:
    print(f"ERROR: {message}", flush=True)
    raise SystemExit(1)


def show_progress():
    last = -5

    def show(percent) -> None:
        nonlocal last
        if percent >= last + 5 or (percent >= 100 > last):
            last = percent
            print(f"{percent:.0f}%", flush=True)

    return show


async def optional_value(lockdown, domain: str, key: str):
    try:
        return await lockdown.get_value(domain, key)
    except Exception as exc:
        print(f"Could not read {key}: {type(exc).__name__}", flush=True)
        return None


async def run(action: str, folder: Path, device_id: str, password: str) -> None:
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service

    lockdown = await create_using_usbmux(serial=device_id or None)
    try:
        if action == "restore":
            if await optional_value(lockdown, "com.apple.fmip", "IsAssociated"):
                fail("Find My iPhone is on. Turn it off (Settings > your name > Find My), restore, then turn it on again.")
        elif await optional_value(lockdown, "com.apple.mobile.backup", "WillEncrypt"):
            print("This iPhone encrypts its backups: you will need the backup password.", flush=True)

        async with Mobilebackup2Service(lockdown) as service:
            if action == "backup":
                folder.mkdir(parents=True, exist_ok=True)
                await service.backup(full=True, backup_directory=folder, progress_callback=show_progress())
                print(f"BACKUP: {folder / lockdown.udid}", flush=True)
            else:
                await service.restore(
                    backup_directory=folder, source=device_id, password=password, system=True, reboot=True,
                    copy=False, settings=True, remove=False, skip_apps=True, progress_callback=show_progress())
    finally:
        await lockdown.close()


def main() -> None:
    if len(sys.argv) not in (3, 4) or sys.argv[1] not in ("backup", "restore"):
        fail(__doc__)
    action, folder = sys.argv[1], Path(sys.argv[2])
    device_id = sys.argv[3] if len(sys.argv) == 4 else ""
    password = sys.stdin.readline().rstrip("\r\n")
    if action == "restore":
        if not device_id:
            fail("The device id is required for a restore.")
        manifest = plistlib.loads((folder / device_id / "Manifest.plist").read_bytes())
        if manifest.get("IsEncrypted") and not password:
            fail("This backup is encrypted. Enter its backup password.")
    try:
        asyncio.run(run(action, folder, device_id, password))
    except ImportError as exc:
        fail(f"pymobiledevice3 is not installed ({exc.name}). Run: python -m pip install -r requirements-iphone.txt")
    except Exception as exc:
        fail(ADVICE.get(type(exc).__name__) or f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
