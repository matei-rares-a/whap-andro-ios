# Data formats

What the converter relies on. These formats are undocumented by their vendors and can change. Facts were gathered from the projects listed at the end; no code was copied from them.

## Android: `msgstore.db.crypt15`

One file, in `Android/media/com.whatsapp/WhatsApp/Databases`. Media is stored separately, unencrypted, in `WhatsApp/Media`.

| Part | Content |
|---|---|
| Header | length-prefixed protobuf containing a 16-byte IV |
| Body | AES-256-GCM over a zlib stream holding a SQLite database |
| Trailer | 16-byte GCM tag, then usually an MD5 of everything before it |

AES key: `HMAC(HMAC(32 zero bytes, root key), "backup encryption" + 0x01)`, SHA-256. The root key is the 64 hex digits shown by WhatsApp.

Main tables: `chat`, `message`, `message_media`, `message_location`, `message_vcard`, `jid`, `jid_map` (hidden LID to phone number) and `group_participant_user`. Times are Unix milliseconds.

## iPhone backup

A folder of files named `sha1(domain-relativePath)`, indexed by the SQLite file `Manifest.db`. Each index row holds an archived `MBFile` record whose path, size, digest and key must match the file. In encrypted backups every file has its own AES-CBC key, wrapped by a class key from the keybag in `Manifest.plist`.

WhatsApp uses the domain `AppDomainGroup-group.net.whatsapp.WhatsApp.shared`. Chats are in `ChatStorage.sqlite`; media is under `Message/Media`.

## iPhone: `ChatStorage.sqlite`

A Core Data store. Times are seconds since 2001-01-01 UTC. `Z_PRIMARYKEY` holds the highest key of each table.

| Table | Content |
|---|---|
| `ZWACHATSESSION` | chats |
| `ZWAMESSAGE` | messages; `ZSTANZAID` is the ID shared with Android, `ZSORT` the order |
| `ZWAMEDIAITEM` | media path, caption (`ZTITLE`), type (`ZVCARDSTRING`), SHA-256 (`ZVCARDNAME`), preview |
| `ZWAGROUPMEMBER`, `ZWAGROUPINFO` | groups |

### Rules that must hold

Users of alicin/wamove found these on real iPhones (iOS 26 and 27) and described them in its pull requests 2, 6, 7 and 9. Breaking them hides chats or crashes WhatsApp.

- `ZMESSAGECOUNTER` is the highest `ZSORT` of the chat plus one.
- `ZLASTSESSION` is set only on the message that `ZLASTMESSAGE` points to.
- `ZIDENTITYVERIFICATIONEPOCH` is the `ZSORT` of one notice and must follow it when messages are renumbered.
- Sent messages have status 8 in one-to-one chats and 6 in groups.
- An incoming group message needs a sender that belongs to the same group.
- A phone that has held several accounts keeps the live database and media in `data/<active-account>/`. The account is in `Library/Preferences/group.net.whatsapp.WhatsApp.shared.plist`.
- A restore never deletes files. Every restored database needs its own `-wal` and `-shm`, or old ones on the phone are replayed over it.
- Documents keep the file name in `ZTEXT` and `ZAUTHORNAME`, and use the section `doc-YYYY-MM`. Voice messages and stickers have no section; other media, including audio files, use `YYYY-MM`. Video notes are type 54.
- Android stores the HD version of a photo or video as a second message, linked in `message_association` (types 12 and 7). The HD file can be missing while the standard one is still there.
- When chats on the iPhone have a `ZWACHATPROPERTIES` row, new chats need one too.
- `lid_display_name` on Android holds the names of people whose number is hidden.

Private flag values are learned from messages written by WhatsApp itself. A backup may contain pending changes in `ChatStorage.sqlite-wal`; they are applied first, and the result carries empty logs.

## Sources

- Jalquin/whatsapp-android-ios-migration-notes
- alicin/wamove (GPL)
- residentsummer/watoi (GPL)
- ElDavoo/wa-crypt-tools (GPL)
- AqibCybery/wa-transfer (MIT)
- doronz88/pymobiledevice3 (GPL), used as a separate, optional program
