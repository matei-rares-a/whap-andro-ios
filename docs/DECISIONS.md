# Architecture decision records

## ADR-001: Use the official WhatsApp transfer flow

**Status:** Superseded by ADR-005; the official flow remains the first choice

**Decision:** The desktop app prepares the user and coordinates a checklist; the official WhatsApp apps perform the actual Android-to-iPhone transfer.

**Reason:** WhatsApp data is protected by app-level security and iOS sandboxing. A Windows helper cannot safely or legitimately inject data into stock iOS WhatsApp.

**Consequences:** The app must never claim autonomous migration, database conversion, or history merging. Users must complete the phone-side prompts.

## ADR-002: Do not merge existing iPhone WhatsApp history

**Status:** Superseded by ADR-005 for the conversion; still true for the official flow

**Decision:** Explain that the official flow replaces the existing iPhone WhatsApp history and cannot merge it with Android history.

**Reason:** The intended official migration flow does not provide a supported history merge.

**Consequences:** Warn users before they begin and advise them to preserve anything important from the iPhone WhatsApp account separately.

## ADR-003: Keep ADB optional and read-only

**Status:** Amended by ADR-005, which allows `adb pull`

**Decision:** Use ADB only for optional device readiness diagnostics.

**Reason:** The core guide should work without developer tooling, and read-only diagnostics minimize risk to the source device.

**Consequences:** Do not add file extraction, backups, package installation/removal, or device mutation.

## ADR-004: Tkinter and standard library first

**Status:** Accepted

**Decision:** Keep the initial desktop app in Tkinter and use the Python standard library for runtime behavior.

**Reason:** This keeps setup small and makes Windows packaging straightforward.

**Consequences:** Add dependencies only when a concrete requirement justifies them. Revisit UI threading if diagnostics become more extensive.

## ADR-005: Convert the Android backup into an iPhone backup

**Status:** Accepted

**Decision:** Decrypt the user's Android backup with their own key, merge it into a copy of an iPhone backup, and restore a backup that contains only WhatsApp's data.

**Reason:** The official transfer failed repeatedly on the project owner's phones. Restoring a backup is the only way to put this data on an iPhone without a jailbreak, and other projects have reported success with it.

**Alternatives considered:** Apple's Move to iOS also moves WhatsApp, but only while setting up an erased iPhone. Logging in on the iPhone does not bring Android history. Using an existing converter was rejected because the candidates are GPL or rely on a wrong schema.

**Consequences:** The formats are undocumented, so an update can break the conversion. Unknown schemas must stop with an error, existing iPhone data is preserved, and an undo copy is always produced.

## ADR-006: Dependencies for the conversion

**Status:** Accepted

**Decision:** Add `cryptography` (AES) and `Pillow` (photo previews). Use pymobiledevice3 only as an optional separate process.

**Reason:** The standard library has no AES or image support. pymobiledevice3 is GPL-3.0 and this project is MIT, so it is neither imported by the app nor bundled.

## ADR-007: Reuse format facts, not code, from other converters

**Status:** Accepted

**Decision:** Follow the database rules other converters proved on real phones, listed in [FORMATS.md](FORMATS.md), with our own implementation. Guide the user through one step at a time.

**Reason:** The closest converter, wamove, is GPL-3.0, while this project is MIT, and its published version needs a Mac.

**Consequences:** Its fixes must be followed by hand. Success with wamove suggests, but does not prove, that this app works on a real phone.
