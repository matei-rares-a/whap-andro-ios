# Agent instructions

These instructions apply to the entire repository.

## Mission

Do everything reasonably possible to help a user move their own WhatsApp history from Android to iPhone:

- guide them through the **official WhatsApp transfer**, which is always the first choice;
- when that fails, **convert** the Android backup and merge it into a copy of an iPhone backup (see ADR-005).

## Non-negotiable product constraints

1. Always describe the conversion as unofficial, and never claim it works on real phones beyond what `docs/TESTING.md` records as verified.
2. Work only on the user's own data, opened with their own backup key and password. Never bypass, guess or extract a key.
3. Never modify source backups. Write to new folders and always produce an undo copy.
4. Keep everything local. Never upload chats, media, contacts, keys or passwords. Never log or save secrets, and never pass them on a command line.
5. Do not require root, a jailbreak or a phone reset. Restoring needs explicit confirmation in the UI and CLI.
   State clearly that the official transfer replaces the iPhone's WhatsApp history, while the conversion keeps and extends it.
6. Do not instruct users to erase/reset the iPhone unless current official WhatsApp instructions specifically require it.
7. Do not retire, wipe, or uninstall the Android source until the user has verified the imported history and media on iPhone.
8. Keep diagnostics privacy-conscious. Never export device serial numbers, phone numbers, account identifiers, chats, contacts, message content, or media.

## Engineering rules

- Keep the app compatible with Windows 10/11 and Python 3.10+ unless a documented decision changes this.
- Prefer Python standard library. Any new dependency must have a clear need, be pinned or bounded appropriately, and be documented in requirements files.
- Keep ADB optional. The guide and checklist must still work when ADB is unavailable.
- ADB must only read from the phone. `adb pull` is allowed for WhatsApp's backup and media. Do not add `backup`, `install`, `uninstall`, `push`, or shell commands that modify device state.
- Keep GPL code out of this MIT repository. pymobiledevice3 stays an optional, separate process and is not bundled.
- Never put secrets, personal data, or user-specific paths into source control.
- Preserve clear error messages and avoid silently swallowing failures.
- UI actions must not claim success until the operation has actually succeeded.
- When packaging with PyInstaller one-file, resolve bundled assets from `sys._MEIPASS` when available and from the source directory otherwise.
- Keep installer scripts restricted to official vendor downloads. Verify downloaded archives before extraction.

## Required workflow for agents

1. Read this file and the relevant documents under `docs/` before changing behavior.
2. Inspect the existing implementation before editing; do not assume the README describes every implementation detail.
3. Identify the user-visible behavior and safety/privacy implications of the change.
4. Make the smallest coherent change.
5. Run syntax checks and the tests relevant to the change. If Windows-only behavior cannot be exercised in the current environment, state that explicitly.
6. Update documentation whenever behavior, requirements, limitations, or user steps change.
7. Review the final diff for privacy regressions, unsupported claims, destructive commands, and broken packaged-resource paths.
8. Report exactly what was changed, what was tested, and what remains unverified.

## Definition of done

A change is not complete merely because code was written. It is complete only when:
- behavior matches the product mission and constraints;
- relevant tests/checks pass, or unrun checks are clearly identified;
- user-facing documentation is accurate;
- agent-facing documentation is updated if architecture or decisions changed;
- no unverified transfer capability is presented as verified.
