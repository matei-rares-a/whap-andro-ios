# Technical constraints and safety boundaries

## WhatsApp and iOS

A Windows process cannot write directly into the data of stock iOS WhatsApp. The only route without a jailbreak is Apple's backup restore, which the conversion uses. Do not attempt to work around iOS security.

The official transfer replaces the iPhone's WhatsApp history. The conversion keeps it and adds the Android history. The restored backup contains only WhatsApp's data, but the phone restarts and some system settings, such as the home-screen layout, may reset.

The precise eligibility requirements, supported Android/iOS versions, and UI prompts can change. Do not hard-code claims as timeless facts. Link to current official guidance and tell users to follow the live in-app prompts.

## ADB

ADB is optional and used for diagnostics and for copying the user's WhatsApp backup. Allowed operations only read from the phone, such as:
- `adb devices`
- `adb shell getprop ...`
- `adb shell dumpsys battery`
- `adb shell df -h /data`
- `adb shell pm path com.whatsapp`
- `adb shell dumpsys package com.whatsapp`
- `adb pull` of `msgstore.db.crypt15` and the WhatsApp media folders
- `adb shell content query` for contact names

Do not add commands that pull other files, create backups, install/uninstall packages, push files, clear app data, change settings, or otherwise mutate the phone.

Treat all ADB output as untrusted device output. Handle missing properties, OEM variations, timeouts, unauthorized devices, and disconnected devices without crashing the app.

## Privacy

The conversion reads chats, media and contact names locally, only to build the result. The app must not upload them, log them or include them in reports. The diagnostic report must not contain:
- ADB device serial numbers;
- phone numbers or account identifiers;
- WhatsApp message content, contacts, chat metadata, encryption keys, databases, or media;
- unrelated device files.

No telemetry or background network communication should be added without an explicit product decision and a clear user-facing disclosure.

## Windows and packaging

- Target Windows 10 and 11.
- Source runtime target: Python 3.10+.
- Runtime dependencies: `cryptography` and `Pillow` (ADR-006); otherwise standard library unless justified.
- PyInstaller one-file builds extract bundled data into `sys._MEIPASS`. Resolve bundled resources from that directory.
- PowerShell execution policy must not be changed globally. The app may invoke the installer with a process-scoped bypass only after user action.
- Installer downloads must come from the official Android developer domain and be validated before extraction.

## UI reliability

The conversion runs on a worker thread. Device checks should eventually move off the Tkinter UI thread, with cancellation and safe UI-thread updates. Until then, keep timeouts bounded and errors visible.
