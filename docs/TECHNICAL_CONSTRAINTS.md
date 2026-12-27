# Technical constraints and safety boundaries

## WhatsApp and iOS

The app must use the official WhatsApp phone-to-phone transfer flow. A normal Windows desktop process cannot write into the private data container of stock iOS WhatsApp. Do not attempt to work around that boundary.

WhatsApp chat history on Android and existing WhatsApp history on iPhone cannot be merged through this workflow. The iPhone WhatsApp history is replaced as part of setting up the transfer. The app must clearly distinguish this from other iPhone data, which this process does not target.

The precise eligibility requirements, supported Android/iOS versions, and UI prompts can change. Do not hard-code claims as timeless facts. Link to current official guidance and tell users to follow the live in-app prompts.

## ADB

ADB is optional and used only for diagnostics. Allowed operations are read-only queries such as:
- `adb devices`
- `adb shell getprop ...`
- `adb shell dumpsys battery`
- `adb shell df -h /data`
- `adb shell pm path com.whatsapp`
- `adb shell dumpsys package com.whatsapp`

Do not add commands that pull files, create backups, install/uninstall packages, push files, clear app data, change settings, or otherwise mutate the phone.

Treat all ADB output as untrusted device output. Handle missing properties, OEM variations, timeouts, unauthorized devices, and disconnected devices without crashing the app.

## Privacy

The app must not collect or export:
- ADB device serial numbers;
- phone numbers or account identifiers;
- WhatsApp message content, contacts, chat metadata, encryption keys, databases, or media;
- unrelated device files.

No telemetry or background network communication should be added without an explicit product decision and a clear user-facing disclosure.

## Windows and packaging

- Target Windows 10 and 11.
- Source runtime target: Python 3.10+.
- Runtime dependencies: standard library unless justified.
- PyInstaller one-file builds extract bundled data into `sys._MEIPASS`. Resolve bundled resources from that directory.
- PowerShell execution policy must not be changed globally. The app may invoke the installer with a process-scoped bypass only after user action.
- Installer downloads must come from the official Android developer domain and be validated before extraction.

## UI reliability

Long-running subprocesses should eventually move off the Tkinter UI thread, with cancellation and safe UI-thread updates. Until then, keep timeouts bounded and errors visible.
