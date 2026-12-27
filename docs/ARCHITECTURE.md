# Architecture

## Product boundary

WhatsApp Transfer Companion is a local Windows preparation and coordination utility. It does not own or implement the WhatsApp migration protocol. The official WhatsApp applications on Android and iPhone perform the transfer.

## Runtime structure

- `app.py`: single-file Tkinter desktop UI, ADB discovery and read-only inspection, transfer checklist, official help links, and JSON diagnostic export.
- `scripts/install-platform-tools.ps1`: optional per-user installation of Google's Android Platform Tools.
- `requirements.txt`: runtime dependencies (currently Python standard library only).
- `requirements-dev.txt`: build tooling such as PyInstaller.
- `.github/workflows/build-windows.yml`: Windows CI packaging workflow.

## Main application flow

1. At startup, the UI searches for `adb` on PATH and common Android SDK locations.
2. If ADB is found, the UI may list device connection states.
3. When the user requests a device check, `AdbClient.inspect()` checks authorization and reads Android properties, battery information, data partition storage, and WhatsApp package/version metadata.
4. The user follows the separate transfer checklist. Checklist state exists only in the running application.
5. The user may export a JSON report containing diagnostic values and checklist completion flags. It intentionally excludes device serials and personal WhatsApp data.

## Boundaries between components

- UI code calls `AdbClient` for diagnostics.
- `AdbClient` wraps subprocess calls to the ADB executable.
- The PowerShell installer is launched only after explicit user action.
- Browser navigation occurs only after the user activates an official help link.

## Packaging

The Windows workflow packages `app.py` as a PyInstaller one-file, windowed executable and includes the `scripts` directory as bundled data. In one-file mode, bundled files are extracted below `sys._MEIPASS`; source execution resolves assets relative to `app.py`.

## Current limitations

- No automated WhatsApp transfer, import, merge, or iPhone inspection.
- No persistent checklist storage.
- No automated validation of imported chats or media.
- ADB inspection currently runs synchronously from the Tkinter UI and may briefly block the interface.
- Device checks depend on Android version, OEM behavior, USB debugging, and ADB availability.
