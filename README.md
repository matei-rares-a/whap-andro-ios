# WhatsApp Transfer Companion

A Windows desktop tool for moving WhatsApp history from Android to iPhone. It offers two routes:

1. **Official transfer** (try this first): a checklist for WhatsApp's own phone-to-phone transfer.
2. **Convert chats** (unofficial): when the official transfer fails, it adds the Android history to a *copy* of an iPhone backup, which you then restore to the iPhone.

> **Status of the conversion:** tested only with synthetic data. It has not been verified on real phones. WhatsApp and Apple do not support it, and it can fail or stop working after an update. Keep the Android phone and a full iPhone backup untouched until you have checked the result.

## Requirements

- Windows 10 or 11 and Python 3.10+.
- iTunes or Apple Devices, for the iPhone USB driver.
- A USB cable for each phone, and USB debugging enabled on Android.
- Free disk space for a full iPhone backup plus about three times the size of the Android WhatsApp media.

## Quick start

1. Install [Python](https://www.python.org/downloads/) and Apple Devices or iTunes.
2. Download this repository.
3. Double-click **`start.cmd`**. The first run downloads the needed packages and takes a few minutes.
4. Follow the steps in the **Convert chats** tab.

`start.cmd` only creates `.venv` inside this folder. To do the same by hand:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-iphone.txt
python app.py
```

## Converting chats

The app shows one step at a time, with what to do on the phones. **Next** is enabled when the step is done. You can close the app and continue later; the key and password are never saved, so you type them again.

| Step | What happens | What changes |
|---|---|---|
| 1. Save the Android history | Copies the encrypted WhatsApp backup and media by USB. Offers to install ADB if it is missing. | Nothing |
| 2. Check the key | Proves that your 64-digit key opens the copy. | Nothing |
| 3. Make the iPhone the main phone | You register WhatsApp on the iPhone, exchange a few messages, turn off Find My and turn on Airplane mode. | Android is logged out; its chats stay |
| 4. Back up the iPhone | Makes a full backup by USB. | Nothing |
| 5. Convert | Adds the Android history to a copy of that backup. | Nothing |
| 6. Restore to the iPhone | Asks for confirmation, then replaces WhatsApp's data and restarts the phone. | **The iPhone** |
| 7. Check the result | You check chats, groups and media. **Undo** restores WhatsApp as it was at step 4. | Only if you use Undo |

Good to know:

- Steps 1 and 2 come before step 3 on purpose: registering on the iPhone logs Android out.
- In step 1 choose the **64-digit key**, not a password or passkey. In step 3 do **not** link the iPhone by QR code.
- The messages exchanged in step 3 show the converter which format details this WhatsApp version uses.
- Messages that arrive between steps 4 and 6 are lost. Airplane mode, with Wi-Fi off, prevents that.
- Find My can turn itself on again. The restore is refused while it is on.
- After the restore the iPhone may show parts of the setup assistant, reset the home-screen layout, or need WhatsApp downloaded again from the App Store.
- Large histories can be slow for a few hours while WhatsApp indexes them.
- To repeat the migration from zero, first reinstall and register WhatsApp on the iPhone, then start again at step 4.
- **Choose files myself...** lets you use an Android copy or an iTunes backup you already have.

The same steps are available from the command line: `python -m converter --help`. Secrets are prompted for, or read from `WA_BACKUP_KEY` and `IPHONE_BACKUP_PASSWORD`.

## What is converted

| Converted | Not converted |
|---|---|
| Text, photos (HD when available), videos, video notes, voice messages, audio, documents, GIFs, stickers, contacts, locations | Calls, polls without text, reactions, view-once media, deleted and system messages |
| One-to-one chats and groups with senders | Status updates, channels, broadcast lists |
| Captions, stars, archived state, original dates | Reply links (the reply text itself is kept) |

Known limits:

- Check groups first. Users of another tool found that imported group history stayed hidden until some internal values were corrected. The same corrections are applied here, but not yet confirmed on real phones with this app.
- Videos have no preview picture. Media already deleted from Android cannot be recovered.
- When several contacts were shared in one message, only the first is kept; the summary counts the others.
- WhatsApp Business and older backup formats (`crypt12`, `crypt14`) are not supported.

## Privacy

- Everything is processed on this PC. The app makes no network requests of its own, apart from links you open and the optional Platform Tools download.
- Android is only read. The source backups are never changed.
- Keys and passwords are kept in memory only. They are not logged, saved or passed on a command line.
- **The work folder contains your private chats and media.** If the iPhone backup is not encrypted, neither is the copy. Delete the folder when you no longer need it.
- The diagnostic report contains no serial numbers, phone numbers, contacts, messages or media.

## Build a Windows executable

```powershell
python -m pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean --onefile --windowed --add-data "scripts;scripts" --name WhatsAppTransferCompanion app.py
```

The executable does not include pymobiledevice3. To back up or restore the iPhone from it, `python` on PATH must have the packages in `requirements-iphone.txt`.

## Contributing

Read [AGENTS.md](AGENTS.md) first, then:

- [Architecture](docs/ARCHITECTURE.md)
- [Data formats](docs/FORMATS.md)
- [Technical constraints](docs/TECHNICAL_CONSTRAINTS.md)
- [Architecture decisions](docs/DECISIONS.md)
- [Roadmap](docs/ROADMAP.md)
- [Testing and release checklist](docs/TESTING.md)

## References

- WhatsApp transfer help: https://faq.whatsapp.com/686469079565350
- Android Platform Tools: https://developer.android.com/tools/releases/platform-tools
- Apple Move to iOS: https://support.apple.com/en-us/118670

## License

MIT. See [LICENSE](LICENSE).
