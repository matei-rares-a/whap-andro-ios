# Architecture

## Product boundary

WhatsApp Transfer Companion is a local Windows preparation and coordination utility. The official WhatsApp apps perform the official transfer. The unofficial conversion works on backup files on this PC; see [FORMATS.md](FORMATS.md).

## Runtime structure

- `start.cmd`: double-click launcher that creates `.venv`, installs changed requirements and opens the app.
- `app.py`: Tkinter window, ADB discovery and read-only inspection, transfer checklist, official help links, and JSON diagnostic export.
- `scripts/install-platform-tools.ps1`: optional per-user installation of Google's Android Platform Tools.
- `converter/`: the conversion, usable without the window through `python -m converter`:
  - `android_pull.py`: copies the backup, media and contact names over ADB;
  - `crypt15.py`: decrypts the Android backup;
  - `android_db.py`: reads chats and messages;
  - `ios_backup.py`: reads an iPhone backup and builds a WhatsApp-only copy;
  - `ios_db.py`: merges messages into `ChatStorage.sqlite`;
  - `pipeline.py`: runs the steps above and cleans up after errors;
  - `iphone_device.py`: starts the iPhone helper;
  - `gui.py`: the Convert chats guide, one step at a time, with long steps on a worker thread. Finished steps are recognised by their files in the work folder.
- `scripts/iphone_tool.py`: backs up or restores the iPhone with pymobiledevice3 in its own process; the password arrives on standard input.
- `requirements.txt`: runtime dependencies. `requirements-iphone.txt`: optional iPhone access.
- `requirements-dev.txt`: build tooling such as PyInstaller.
- `.github/workflows/build-windows.yml`: Windows CI packaging workflow.

## Main application flow

1. At startup, the UI searches for `adb` on PATH and common Android SDK locations.
2. If ADB is found, the UI may list device connection states.
3. When the user requests a device check, `AdbClient.inspect()` checks authorization and reads Android properties, battery information, data partition storage, and WhatsApp package/version metadata.
4. The user follows the separate transfer checklist. Checklist state exists only in the running application.
5. The user may export a JSON report containing diagnostic values and checklist completion flags. It intentionally excludes device serials and personal WhatsApp data.

## Conversion flow

1. Decrypt the Android backup into a temporary folder and verify its authentication tag.
2. Copy only WhatsApp's files from the iPhone backup, twice: `original` (undo) and `converted`.
3. Merge into `ChatStorage.sqlite`, skipping messages already present, and add media to `converted`.
4. Check the database and backup structure, then save. Any error removes both copies.

## Boundaries between components

- UI code calls `AdbClient` for diagnostics.
- `AdbClient` wraps subprocess calls to the ADB executable.
- The PowerShell installer is launched only after explicit user action.
- Browser navigation occurs only after the user activates an official help link.

## Packaging

The Windows workflow packages `app.py` as a PyInstaller one-file, windowed executable and includes the `scripts` directory as bundled data. In one-file mode, bundled files are extracted below `sys._MEIPASS`; source execution resolves assets relative to `app.py`.

## Current limitations

- The conversion has not been verified on real phones.
- No persistent checklist storage.
- No automated validation of imported chats or media.
- ADB inspection currently runs synchronously from the Tkinter UI and may briefly block the interface.
- Device checks depend on Android version, OEM behavior, USB debugging, and ADB availability.
