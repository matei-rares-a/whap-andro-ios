# Testing and release checklist

## Local checks

Run from the repository root:

```powershell
py -3 -m py_compile app.py
```

If development dependencies are installed, build the executable:

```powershell
python -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --add-data "scripts;scripts" --name WhatsAppTransferCompanion app.py
```

Then verify that `dist\WhatsAppTransferCompanion.exe` exists and launches on a supported Windows machine.

## Manual test matrix

| Scenario | Expected result |
|---|---|
| ADB absent | Guide remains usable; diagnostics explain that ADB is unavailable. |
| No phone connected | No crash; user is told no authorized device was found. |
| Phone unauthorized | Clear instruction to unlock phone and accept USB debugging authorization. |
| Authorized Android phone | Android release, SDK, battery, storage, and WhatsApp package details are shown when available. |
| WhatsApp absent | App clearly reports that the package was not detected. |
| ADB command times out/fails | Error is visible; app remains usable. |
| Export report | Valid UTF-8 JSON is written to the chosen path. |
| Privacy review | Export contains no serial number, phone number, account ID, messages, contacts, or media. |
| Source execution | Installer script is found relative to the source file. |
| PyInstaller one-file execution | Bundled installer script is found under the PyInstaller extraction directory. |
| Checklist | All steps can be reached by scrolling and toggled. |

## CI expectations

The Windows GitHub Actions workflow should:
1. Check out the repository.
2. Set up the supported Python version.
3. Install build dependencies.
4. Run `py_compile`.
5. Build the one-file executable with the PowerShell installer bundled.
6. Upload the executable as a workflow artifact.

## Release gate

Do not publish a release or tell users the executable is ready until the latest workflow succeeds and the executable has been launched on Windows. A successful CI build alone does not prove that the full phone transfer works; that transfer remains a WhatsApp-controlled phone-side process.
