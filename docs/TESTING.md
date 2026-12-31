# Testing and release checklist

## Local checks

Run from the repository root:

```powershell
python -m pip install -r requirements-dev.txt
python -m compileall -q app.py converter scripts
python -m pytest -q
```

The tests build synthetic Android and iPhone backups and run the full conversion on them. They do not prove that WhatsApp accepts the result.

One-time checks with outside evidence, not part of the test suite (2026-12-29):

- `msgstore.db.crypt15` from the wa-crypt-tools test data decrypts to exactly its published `msgstore.db`. Its 2.26 backup also decrypts and opens.
- 200,000 synthetic messages and 3,000 images in the real 2.26 Android schema converted in about 90 seconds. Read back with `iphone_backup_decrypt`, every text, date, direction and image matched. The iPhone side was synthetic.

## Real-device verification of the conversion

**Nothing has been verified on real phones yet.** Record each attempt here: date, Android/iOS and WhatsApp versions, and whether each item worked.

- [ ] `start.cmd` on a PC without the packages
- [ ] Android copy over ADB
- [ ] iPhone backup, encrypted and unencrypted
- [ ] Restore completes and WhatsApp stays registered
- [ ] One-to-one chats, groups and existing iPhone chats are visible and in order
- [ ] Photos, videos, voice messages and documents open
- [ ] New messages can be sent and received after the restore
- [ ] Undo brings back the earlier state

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
| `start.cmd` | First run installs the packages and opens the app; later runs open it directly. |
| Convert chats guide | Next stays disabled until the step is done; reopening continues at the right step; a wrong key is reported before the iPhone is touched. |
| Checklist | All steps can be reached by scrolling and toggled. |

## CI expectations

The Windows GitHub Actions workflow should:
1. Check out the repository.
2. Set up the supported Python version.
3. Install build dependencies.
4. Compile the sources and run the tests.
5. Build the one-file executable with the PowerShell installer bundled.
6. Upload the executable as a workflow artifact.

## Release gate

Do not publish a release or tell users the executable is ready until the latest workflow succeeds and the executable has been launched on Windows. A successful CI build alone does not prove that the full phone transfer works; verify that separately, as listed above.
