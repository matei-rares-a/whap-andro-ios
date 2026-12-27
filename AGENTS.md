# Agent instructions

These instructions apply to the entire repository.

## Mission

Maintain a Windows desktop companion that helps a user prepare for and coordinate the **official WhatsApp Android-to-iPhone migration**. The phones and WhatsApp apps perform the actual migration. This project is not a WhatsApp database converter or an unofficial migration engine.

## Non-negotiable product constraints

1. Never claim that this desktop app transfers, imports, merges, decrypts, backs up, or injects WhatsApp chats.
2. Never read, parse, copy, decrypt, upload, or modify WhatsApp private databases, keys, message stores, or media.
3. Never attempt to write into the iOS WhatsApp sandbox or bypass iOS security.
4. Never present unsupported database manipulation, jailbreak-only approaches, or third-party migration utilities as part of this app.
5. Be explicit that existing iPhone WhatsApp history is replaced by the official transfer flow and histories cannot be merged. Other iPhone data is outside the WhatsApp transfer.
6. Do not instruct users to erase/reset the iPhone unless current official WhatsApp instructions specifically require it. The intended route here is the WhatsApp in-app transfer route.
7. Do not retire, wipe, or uninstall the Android source until the user has verified the imported history and media on iPhone.
8. Keep diagnostics privacy-conscious. Never export device serial numbers, phone numbers, account identifiers, chats, contacts, message content, or media.

## Engineering rules

- Keep the app compatible with Windows 10/11 and Python 3.10+ unless a documented decision changes this.
- Prefer Python standard library. Any new dependency must have a clear need, be pinned or bounded appropriately, and be documented in requirements files.
- Keep ADB optional. The guide and checklist must still work when ADB is unavailable.
- ADB operations must remain read-only. Do not add `adb pull`, `backup`, `install`, `uninstall`, `push`, or shell commands that modify device state.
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
- no unsupported transfer capability is implied.
