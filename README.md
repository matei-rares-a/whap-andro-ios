# WhatsApp Transfer Companion

A Windows desktop companion for preparing and safely coordinating the **official WhatsApp Android-to-iPhone chat transfer**.

> **Important limitation:** WhatsApp performs the actual migration inside its own Android and iPhone apps. This desktop tool cannot read, decrypt, inject, merge, or move WhatsApp databases. It deliberately does not attempt unsupported access to WhatsApp private data or the iOS app sandbox.

## What it does

- Detects an Android device through Android Debug Bridge (ADB).
- Checks ADB authorization, Android version, battery, available storage, and whether WhatsApp is installed.
- Guides you through the official WhatsApp transfer flow with a clear, ordered checklist.
- Opens the relevant official help and setup pages.
- Exports a privacy-conscious diagnostic report. Device serial numbers and personal chat data are never included.
- Keeps the Android source intact until you confirm the iPhone has the expected chats and media.

## What it does not do

- It does not transfer chats by itself. The WhatsApp apps do that directly.
- It does not back up, parse, decrypt, or upload WhatsApp databases or media.
- It cannot merge Android history with existing iPhone WhatsApp history.
- It cannot verify the contents of your iPhone WhatsApp account from Windows.
- It does not require an iPhone factory reset for the WhatsApp in-app transfer route. The existing WhatsApp data on the iPhone is replaced; other iPhone data is not part of this process.

## Requirements

- Windows 10 or 11.
- Python 3.10+ to run from source, or use the packaged Windows release.
- Android 10 or later (confirm the current WhatsApp requirements before starting).
- WhatsApp installed and working on the Android phone.
- A USB cable and USB debugging enabled for the optional ADB checks.
- Both phones charged, nearby, and connected to a reliable power source during migration.
- The same phone number on both devices.

ADB is optional. The guide remains usable without it.

## Run from source

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

## Install Android Platform Tools (optional)

Run `scripts\install-platform-tools.ps1` in PowerShell. It downloads Google's official Platform Tools ZIP, verifies that it can be opened, and installs it under the current user's LocalAppData directory. Restart the app after installation.

Alternatively, install Platform Tools manually from the official Android developer page:
https://developer.android.com/tools/releases/platform-tools

## Build a Windows executable

The GitHub Actions workflow builds a standalone Windows executable on every push to `main` and for manually triggered runs. You can also build locally:

```powershell
python -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --add-data "scripts;scripts" --name WhatsAppTransferCompanion app.py
```

The executable is created in `dist\WhatsAppTransferCompanion.exe`.

## Safe transfer sequence

1. Keep WhatsApp working on Android. Do not uninstall it, clear its data, or reset the phone.
2. Confirm you can open the Android WhatsApp account and see the expected conversations and media.
3. Review the warnings in this app. Save anything important currently on iPhone WhatsApp that you may need later; the histories cannot be merged.
4. On iPhone, uninstall WhatsApp and reinstall it from the App Store if it was already registered. Do not verify/register the number yet.
5. On Android, open WhatsApp > Settings > Chats > Transfer chats > Start (wording can vary by version).
6. Follow WhatsApp's on-screen instructions and scan the QR code using the iPhone's WhatsApp transfer flow.
7. Keep both phones unlocked, nearby, powered, and connected as instructed. Do not switch apps unnecessarily.
8. Complete WhatsApp registration on the iPhone with the same phone number and wait for the import to finish.
9. Check several old and recent chats, group chats, photos, videos, documents, and voice messages.
10. Only after you are satisfied, decide whether to keep or retire the Android installation. Keep it untouched until verification is complete.

The exact prompts can change with WhatsApp releases. Always follow the current on-screen instructions and official help page if they differ from this guide.

## Privacy and security

- No network calls are made by the app except when you explicitly open a link in your browser.
- ADB commands are read-only device queries. The app does not issue install, uninstall, shell-write, backup, or file-pull commands.
- Diagnostic export omits the ADB serial number and does not include messages, contacts, media, phone number, or account identifiers.
- The app does not request administrator privileges.

## Official references

- WhatsApp: https://faq.whatsapp.com/686469079565350
- Android Platform Tools: https://developer.android.com/tools/releases/platform-tools
- Apple Move to iOS: https://support.apple.com/en-us/118670

## License

MIT. See [LICENSE](LICENSE).


## Maintainer and AI-agent documentation

Before changing the project, read [AGENTS.md](AGENTS.md). It defines the product mission, mandatory safety/privacy constraints, engineering rules, and definition of done.

Additional project documentation:

- [Architecture](docs/ARCHITECTURE.md) — runtime components, data flow, packaging, and current limitations.
- [Technical constraints](docs/TECHNICAL_CONSTRAINTS.md) — WhatsApp/iOS boundaries, allowed ADB operations, privacy, and Windows requirements.
- [Architecture decisions](docs/DECISIONS.md) — accepted decisions and their rationale.
- [Roadmap](docs/ROADMAP.md) — prioritized future work and explicit out-of-scope items.
- [Testing and release checklist](docs/TESTING.md) — local checks, manual test matrix, CI expectations, and release gate.

These documents are the project handoff for future human and AI contributors. Update them when implementation behavior or project decisions change.
