# Roadmap

This is a proposal, not a promise that every item will be implemented. Prioritize correctness, safety, and clear user guidance over feature count.

## P0 — Conversion

- [ ] Verify the whole conversion on real phones and record versions and results in `TESTING.md`.
- [ ] Confirm that converted groups appear in WhatsApp on iOS.
- [ ] Convert reply links and reactions.
- [ ] Add video previews, mentions and entries in the Links tab.

## P0 — Reliability and release hygiene

- [ ] Fix and verify PyInstaller one-file resource lookup for the bundled PowerShell installer.
- [ ] Add automated tests for ADB output parsing and report privacy.
- [ ] Verify the Windows executable workflow and document how to obtain its artifact.
- [ ] Review official WhatsApp eligibility requirements and refresh links/instructions when they change.

## P1 — Better diagnostics

- [ ] Move ADB subprocess calls to a worker thread so the UI stays responsive.
- [ ] Add explicit timeout handling and a cancel/retry experience.
- [ ] Improve parsing for OEM-specific battery and storage output.
- [ ] Add tests using representative ADB output fixtures, including unauthorized and disconnected states.
- [ ] Show a clear readiness summary without implying that readiness guarantees a successful transfer.

## P2 — User experience

- [ ] Persist checklist progress locally only if users explicitly opt in; document where it is stored.
- [ ] Add a pre-transfer warning acknowledgement for replacement of iPhone WhatsApp history.
- [ ] Add a post-transfer manual verification checklist with categories for chats, groups, photos, videos, documents, and voice messages.
- [ ] Improve accessibility, keyboard navigation, and high-DPI layout.

## Out of scope

- Root, jailbreak or exploit-based access.
- WhatsApp Business and backups without the user's key.
- Bypassing WhatsApp verification or platform security.
- Uploading private WhatsApp data to a server.
