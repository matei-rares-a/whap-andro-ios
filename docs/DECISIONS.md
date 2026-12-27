# Architecture decision records

## ADR-001: Use the official WhatsApp transfer flow

**Status:** Accepted

**Decision:** The desktop app prepares the user and coordinates a checklist; the official WhatsApp apps perform the actual Android-to-iPhone transfer.

**Reason:** WhatsApp data is protected by app-level security and iOS sandboxing. A Windows helper cannot safely or legitimately inject data into stock iOS WhatsApp.

**Consequences:** The app must never claim autonomous migration, database conversion, or history merging. Users must complete the phone-side prompts.

## ADR-002: Do not merge existing iPhone WhatsApp history

**Status:** Accepted

**Decision:** Explain that the official flow replaces the existing iPhone WhatsApp history and cannot merge it with Android history.

**Reason:** The intended official migration flow does not provide a supported history merge.

**Consequences:** Warn users before they begin and advise them to preserve anything important from the iPhone WhatsApp account separately.

## ADR-003: Keep ADB optional and read-only

**Status:** Accepted

**Decision:** Use ADB only for optional device readiness diagnostics.

**Reason:** The core guide should work without developer tooling, and read-only diagnostics minimize risk to the source device.

**Consequences:** Do not add file extraction, backups, package installation/removal, or device mutation.

## ADR-004: Tkinter and standard library first

**Status:** Accepted

**Decision:** Keep the initial desktop app in Tkinter and use the Python standard library for runtime behavior.

**Reason:** This keeps setup small and makes Windows packaging straightforward.

**Consequences:** Add dependencies only when a concrete requirement justifies them. Revisit UI threading if diagnostics become more extensive.
