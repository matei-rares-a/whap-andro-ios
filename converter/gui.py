"""The "Convert chats" tab: a guided, one-step-at-a-time conversion."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from . import ConversionError
from .android_pull import BACKUP_NAME, pull_android
from .ios_backup import find_backups, is_encrypted
from .iphone_device import backup_iphone, restore_iphone
from .pipeline import check_android, convert

RESTORE_WARNING = (
    "This replaces WhatsApp's data on the connected iPhone with the selected copy and restarts the phone. "
    "It is unofficial and can fail.\n\n"
    "Continue only if:\n"
    "• you have a full iPhone backup;\n"
    "• the Android phone still has WhatsApp and its chats;\n"
    "• Find My iPhone is off and the iPhone is unlocked.\n\nRestore now?")


@dataclass(frozen=True)
class Step:
    """One page of the guide.

    :param done: returns a short status when the step's result exists, otherwise None.
    """

    title: str
    text: str
    button: str
    action: Callable[[], None]
    done: Callable[[], str | None]
    secret: tuple[str, str] | None = None


def _when(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


class ConverterTab(ttk.Frame):
    """Guide the user through the conversion, running each long step on a worker thread.

    Finished steps are recognised by their files in the work folder, so the guide can be closed
    and continued later. Secrets are never stored and must be typed again.

    :param find_adb: callable returning the ADB path or None.
    :param install_adb: callable that starts the ADB installer.
    """

    def __init__(self, parent, find_adb, install_adb):
        super().__init__(parent, padding=16)
        self.find_adb = find_adb
        self.install_adb = install_adb
        self.events: queue.Queue = queue.Queue()
        self.fields = {name: tk.StringVar() for name in ("work", "android", "media", "iphone", "key", "password")}
        self.busy = False
        self.key_status: str | None = None
        self.registered = False
        self.restored = False
        self.steps = self._steps()
        self.fields["work"].set(str(Path.home() / "WhatsAppConversion"))
        self._find_existing()
        if self._conversion():
            self.index = 5
        else:
            self.index = 1 if self._android_status() else 0
        self._build()
        for name in ("work", "android", "key", "iphone"):
            self.fields[name].trace_add("write", lambda *_args, name=name: self._changed(name))
        self._refresh()

    def _steps(self) -> list[Step]:
        return [
            Step("Save the Android history",
                 "On Android, in WhatsApp: Settings > Chats > Chat backup > End-to-end encrypted backup. Turn it on, "
                 "choose the 64-digit key (not a password or passkey) and write the key down. Tap Back up and wait.\n\n"
                 "Then turn on USB debugging (Settings > Developer options), connect the phone by USB, unlock it "
                 "and accept the prompt. Nothing on the phone is changed.",
                 "Copy from Android", self.copy_android, self._android_status),
            Step("Check the key",
                 "Type the 64-digit key. This proves the copy can be opened before you change anything on the iPhone.",
                 "Check key", self.check_key, lambda: self.key_status, ("key", "64-digit key")),
            Step("Make the iPhone the main phone",
                 "1. Install WhatsApp on the iPhone and register with your phone number and the SMS code. Do not link it "
                 "by QR code. This logs Android out: do not uninstall WhatsApp there or clear its data.\n"
                 "2. On the iPhone, send and receive a text and a photo, in a one-to-one chat and in a group. Then close "
                 "WhatsApp and open it once more.\n"
                 "3. Turn off Find My (Settings > your name > Find My).\n"
                 "4. Turn on Airplane mode and turn off Wi-Fi. Leave both like that until the restore is finished, "
                 "otherwise new messages are lost.",
                 "I have done all of this", self.confirm_registered,
                 lambda: "Confirmed." if self.registered else None),
            Step("Back up the iPhone",
                 "Connect the iPhone by USB, unlock it, tap Trust and enter the passcode when asked. The backup is a full "
                 "one: it needs as much disk space as the iPhone uses, and can take hours.\n\n"
                 "It must be made after the previous step. Continue with an existing backup only if it was.",
                 "Back up iPhone", self.backup, self._iphone_status),
            Step("Convert",
                 "This adds the Android history to a copy of the iPhone backup. Neither phone changes. "
                 "If your iPhone backups are encrypted, type the backup password; otherwise leave it empty.",
                 "Convert", self.convert, self._conversion_status, ("password", "iPhone backup password")),
            Step("Restore to the iPhone",
                 "This is the only step that changes the iPhone. It replaces WhatsApp's data and restarts the phone. "
                 "Check first that Find My is still off; it can turn itself on again. "
                 "If the backup is encrypted, the backup password is needed here too.",
                 "Restore to iPhone", lambda: self.restore("converted"),
                 lambda: "Restored." if self.restored else self._conversion_status(),
                 ("password", "iPhone backup password")),
            Step("Check the result",
                 "Turn off Airplane mode and open WhatsApp. Check old chats, groups, photos, videos, documents and voice "
                 "messages. Large histories can be slow for a few hours while WhatsApp indexes them. Turn Find My on again.\n\n"
                 "Keep the Android phone untouched until you are satisfied. If something is wrong, turn Find My off and use "
                 "Undo: it brings back WhatsApp as it was at the iPhone backup.",
                 "Undo", lambda: self.restore("original"), lambda: None, ("password", "iPhone backup password"))]

    def _build(self) -> None:
        ttk.Label(self, style="Sub.TLabel", wraplength=820, justify="left",
                  text="Unofficial, and not yet verified on real phones. Works on copies on this PC; nothing is uploaded."
                  ).pack(anchor="w", pady=(0, 8))
        card = ttk.Frame(self, style="Card.TFrame", padding=14)
        card.pack(fill="x")
        self.title_label = ttk.Label(card, style="CardTitle.TLabel")
        self.title_label.pack(anchor="w")
        self.text_label = ttk.Label(card, style="Value.TLabel", wraplength=790, justify="left")
        self.text_label.pack(anchor="w", pady=8)
        self.secret_row = ttk.Frame(card, style="Card.TFrame")
        self.secret_label = ttk.Label(self.secret_row, style="Value.TLabel")
        self.secret_label.pack(side="left")
        self.secret_entry = ttk.Entry(self.secret_row, show="•")
        self.secret_entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.action_button = ttk.Button(card, style="Accent.TButton", command=lambda: self.steps[self.index].action())
        self.action_button.pack(anchor="w", pady=(4, 0))
        self.status_label = ttk.Label(card, style="Value.TLabel", wraplength=790, justify="left")
        self.status_label.pack(anchor="w", pady=(8, 0))

        navigation = ttk.Frame(self)
        navigation.pack(fill="x", pady=8)
        self.back_button = ttk.Button(navigation, text="< Back", command=lambda: self._go(-1))
        self.back_button.pack(side="left")
        self.next_button = ttk.Button(navigation, text="Next >", command=lambda: self._go(1))
        self.next_button.pack(side="left", padx=8)
        ttk.Button(navigation, text="Choose files myself...", command=self._choose_files).pack(side="right")
        self.log = tk.Text(self, height=6, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.log.pack(fill="both", expand=True)

    def _choose_files(self) -> None:
        """Open a window for using copies made in another way."""
        if self.busy:
            return
        window = tk.Toplevel(self, background="#ffffff")
        window.title("Files")
        window.transient(self.winfo_toplevel())
        window.grab_set()
        form = ttk.Frame(window, style="Card.TFrame", padding=16)
        form.pack(fill="both", expand=True)
        form.columnconfigure(1, weight=1)
        for row, (name, label, browse) in enumerate((
                ("work", "Work folder", self._pick_folder), ("android", "Android backup (.crypt15)", self._pick_file),
                ("media", "Android Media folder", self._pick_folder), ("iphone", "iPhone backup folder", self._pick_folder))):
            ttk.Label(form, text=label, style="Value.TLabel").grid(row=row, column=0, sticky="w", pady=2)
            ttk.Entry(form, textvariable=self.fields[name], width=60).grid(row=row, column=1, sticky="ew", padx=8, pady=2)
            ttk.Button(form, text="Browse", command=lambda browse=browse, name=name: browse(name)).grid(
                row=row, column=2, pady=2)
        ttk.Button(form, text="Close", command=window.destroy).grid(row=4, column=2, pady=(8, 0))

    def _go(self, direction: int) -> None:
        self.index = min(max(self.index + direction, 0), len(self.steps) - 1)
        self._refresh()

    def _refresh(self) -> None:
        """Show the current step and enable only what is possible now."""
        step = self.steps[self.index]
        status = step.done()
        self.title_label.configure(text=f"Step {self.index + 1} of {len(self.steps)}: {step.title}")
        self.text_label.configure(text=step.text)
        self.action_button.configure(text=step.button, state="disabled" if self.busy else "normal")
        self.status_label.configure(text="Working... keep the phone connected." if self.busy else
                                    f"✓ {status}" if status else "")
        if step.secret:
            name, label = step.secret
            self.secret_label.configure(text=label)
            self.secret_entry.configure(textvariable=self.fields[name], state="disabled" if self.busy else "normal")
            self.secret_row.pack(fill="x", pady=(0, 8), before=self.action_button)
        else:
            self.secret_row.pack_forget()
        self.back_button.configure(state="disabled" if self.busy or self.index == 0 else "normal")
        last = self.index == len(self.steps) - 1
        self.next_button.configure(state="normal" if status and not self.busy and not last else "disabled")

    def _changed(self, name: str) -> None:
        if name == "work":
            self._find_existing()
        if name in ("android", "key"):
            self.key_status = None
        self._refresh()

    def _find_existing(self) -> None:
        """Fill in the newest copies already in the work folder."""
        work = Path(self.fields["work"].get())
        android = sorted(work.glob(f"android*/{BACKUP_NAME}"), key=lambda path: path.stat().st_mtime)
        if android:
            self.fields["android"].set(str(android[-1]))
            self.fields["media"].set(str(android[-1].parent / "Media"))
        iphone = sorted(work.glob("iphone/*/Manifest.db"), key=lambda path: path.stat().st_mtime)
        backups = [iphone[-1].parent] if iphone else find_backups()
        if backups:
            self.fields["iphone"].set(str(backups[0]))

    def _android_status(self) -> str | None:
        path = Path(self.fields["android"].get())
        return f"Android backup from {_when(path)}. Newer messages are not in it." if path.is_file() else None

    def _iphone_status(self) -> str | None:
        path = Path(self.fields["iphone"].get()) / "Manifest.db"
        return f"iPhone backup from {_when(path)}: {path.parent}" if path.is_file() else None

    def _conversion(self) -> Path | None:
        """Return the newest finished conversion's converted device folder."""
        found = sorted(Path(self.fields["work"].get()).glob("conversion-*/converted/*/Manifest.db"))
        return found[-1].parent if found else None

    def _conversion_status(self) -> str | None:
        path = self._conversion()
        return f"Conversion from {_when(path / 'Manifest.db')} is ready." if path else None

    def _pick_folder(self, name: str) -> None:
        if path := filedialog.askdirectory(mustexist=name != "work"):
            self.fields[name].set(path)

    def _pick_file(self, name: str) -> None:
        if path := filedialog.askopenfilename(filetypes=[("WhatsApp backup", "*.crypt15 *.db"), ("All files", "*.*")]):
            self.fields[name].set(path)

    def _path(self, name: str, label: str) -> Path:
        value = self.fields[name].get().strip()
        if not value:
            raise ConversionError(f"Fill in: {label}.")
        return Path(value)

    def _write(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _start(self, work, done) -> None:
        """Run work(progress) on a thread, then done(result) on the UI thread."""
        self.busy = True
        self._refresh()

        def target() -> None:
            try:
                self.events.put((done, work(lambda text: self.events.put((self._write, text)))))
            except (ConversionError, OSError) as exc:
                self.events.put((self._failed, str(exc)))
            except Exception as exc:
                traceback.print_exc()
                self.events.put((self._failed, f"Unexpected error: {type(exc).__name__}: {exc}"))
            self.events.put((None, None))

        threading.Thread(target=target, daemon=True).start()
        self._poll()

    def _poll(self) -> None:
        while True:
            try:
                handler, value = self.events.get_nowait()
            except queue.Empty:
                self.after(100, self._poll)
                return
            if handler is None:
                self.busy = False
                self._refresh()
                return
            handler(value)

    def _failed(self, text: str) -> None:
        self._write("Failed: " + text)
        messagebox.showerror("Conversion", text)

    def copy_android(self) -> None:
        """Copy the encrypted backup and media from the connected Android phone."""
        adb = self.find_adb()
        if not adb:
            if messagebox.askyesno("Android tools", "Google's Android Platform Tools (ADB) are needed to read the phone. "
                                                    "Download and install them now? Then press the button again."):
                self.install_adb()
            return
        try:
            folder = self._path("work", "Work folder") / "android"
        except ConversionError as exc:
            self._failed(str(exc))
            return
        if (folder / BACKUP_NAME).exists():
            folder = folder.with_name(f"android-{datetime.now():%Y%m%d-%H%M%S}")

        def done(path: Path) -> None:
            self.fields["android"].set(str(path))
            self.fields["media"].set(str(path.parent / "Media"))
            self._write("Android copy finished.")

        self._start(lambda progress: pull_android(adb, folder, progress), done)

    def check_key(self) -> None:
        """Prove that the typed key opens the Android backup."""
        try:
            android = self._path("android", "Android backup")
            work = self._path("work", "Work folder")
            work.mkdir(parents=True, exist_ok=True)
        except (ConversionError, OSError) as exc:
            self._failed(str(exc))
            return
        key = self.fields["key"].get()

        def done(summary: str) -> None:
            self.key_status = summary
            self._write(summary)

        self._start(lambda _progress: check_android(android, key, work), done)

    def confirm_registered(self) -> None:
        """Record the user's confirmation of the steps done on the iPhone."""
        self.registered = True
        self._go(1)

    def backup(self) -> None:
        """Make a full backup of the connected iPhone."""
        try:
            folder = self._path("work", "Work folder") / "iphone"
        except ConversionError as exc:
            self._failed(str(exc))
            return

        def done(path: Path) -> None:
            self.fields["iphone"].set(str(path))
            self._write("iPhone backup finished.")

        self._start(lambda progress: backup_iphone(folder, progress), done)

    def convert(self) -> None:
        """Merge the Android history into a copy of the iPhone backup."""
        try:
            android = self._path("android", "Android backup")
            iphone = self._path("iphone", "iPhone backup folder")
            work = self._path("work", "Work folder")
            if not self.fields["password"].get() and is_encrypted(iphone):
                raise ConversionError("This iPhone backup is encrypted. Type its backup password.")
        except (ConversionError, OSError) as exc:
            self._failed(str(exc))
            return
        media = self.fields["media"].get().strip()
        contacts = android.parent / "contacts.json"
        options = {
            "key": self.fields["key"].get(), "password": self.fields["password"].get(),
            "media": Path(media) if media else None, "contacts": contacts if contacts.is_file() else None}

        def done(result) -> None:
            self.restored = False
            self._write(result.summary())
            messagebox.showinfo("Conversion", "Conversion finished. Nothing on the iPhone has changed yet.\n\n"
                                              "Check the counts in the log before restoring.")

        self._start(lambda progress: convert(android, iphone, work, progress=progress, **options), done)

    def restore(self, which: str) -> None:
        """Restore the converted copy, or the untouched one to undo."""
        converted = self._conversion()
        if converted is None:
            self._failed("There is no finished conversion in the work folder.")
            return
        path = converted.parent.parent / which / converted.name
        details = f"Copy made on {_when(converted / 'Manifest.db')}. WhatsApp messages newer than its iPhone backup are lost."
        if not messagebox.askyesno(
                "Restore to iPhone", f"{RESTORE_WARNING}\n\n{details}\n{path}", icon="warning", default="no"):
            return
        password = self.fields["password"].get()

        def done(_result) -> None:
            self.restored = which == "converted"
            self._write("Restore finished. The iPhone restarts now. Check the chats before changing anything on Android.")

        self._start(lambda progress: restore_iphone(path, password, progress), done)
