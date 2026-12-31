from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tkinter as tk
import webbrowser
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from converter.gui import ConverterTab

APP_NAME = "WhatsApp Transfer Companion"
WHATSAPP_PACKAGE = "com.whatsapp"
WHATSAPP_HELP = "https://faq.whatsapp.com/686469079565350"
PLATFORM_TOOLS = "https://developer.android.com/tools/releases/platform-tools"
MOVE_TO_IOS = "https://support.apple.com/en-us/118670"


@dataclass
class DeviceReport:
    connected: bool = False
    authorized: bool = False
    android_release: str = "Not checked"
    sdk_level: str = "Not checked"
    battery: str = "Not checked"
    storage: str = "Not checked"
    whatsapp_installed: str = "Not checked"
    whatsapp_version: str = "Not checked"
    adb_available: bool = False
    checked_at_utc: str = ""


def find_adb() -> str | None:
    candidates = [
        shutil.which("adb"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"),
        os.path.join(os.environ.get("USERPROFILE", ""), "AppData", "Local", "Android", "Sdk", "platform-tools", "adb.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Android", "platform-tools", "adb.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Android", "platform-tools", "adb.exe"),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


class AdbClient:
    def __init__(self, executable: str):
        self.executable = executable

    def run(self, *args: str, timeout: int = 12) -> str:
        completed = subprocess.run(
            [self.executable, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()
            raise RuntimeError(detail or f"ADB exited with code {completed.returncode}")
        return completed.stdout.strip()

    def device_state(self) -> tuple[bool, bool]:
        output = self.run("devices")
        rows = [line.split() for line in output.splitlines()[1:] if line.strip()]
        usable = [row for row in rows if len(row) >= 2 and row[1] == "device"]
        unauthorized = any(len(row) >= 2 and row[1] == "unauthorized" for row in rows)
        return bool(usable), unauthorized

    def shell(self, *args: str) -> str:
        return self.run("shell", *args)

    def inspect(self) -> DeviceReport:
        report = DeviceReport(adb_available=True)
        connected, unauthorized = self.device_state()
        report.connected = connected
        report.authorized = connected
        if not connected:
            if unauthorized:
                report.authorized = False
                raise PermissionError("The phone is visible but has not authorized this computer. Unlock it and accept the USB debugging prompt.")
            raise RuntimeError("No authorized Android device found. Check the USB cable, USB mode, and USB debugging.")
        report.android_release = self.shell("getprop", "ro.build.version.release") or "Unknown"
        report.sdk_level = self.shell("getprop", "ro.build.version.sdk") or "Unknown"
        battery = self.shell("dumpsys", "battery")
        level = next((line.split(":", 1)[1].strip() for line in battery.splitlines() if line.strip().startswith("level:")), None)
        status = next((line.split(":", 1)[1].strip() for line in battery.splitlines() if line.strip().startswith("status:")), None)
        report.battery = f"{level}% (status {status})" if level and status else "Unavailable"
        df = self.shell("df", "-h", "/data")
        report.storage = df.splitlines()[-1].strip() if len(df.splitlines()) > 1 else "Unavailable"
        package = self.shell("pm", "path", WHATSAPP_PACKAGE)
        report.whatsapp_installed = "Yes" if package.startswith("package:") else "No"
        if report.whatsapp_installed == "Yes":
            details = self.shell("dumpsys", "package", WHATSAPP_PACKAGE)
            version = next((line.split("=", 1)[1].strip() for line in details.splitlines() if "versionName=" in line), None)
            report.whatsapp_version = version or "Installed (version unavailable)"
        else:
            report.whatsapp_version = "Not installed"
        report.checked_at_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return report


class TransferCompanion(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("900x800")
        self.minsize(760, 650)
        self.configure(bg="#f4f6fa")
        self.adb_path = find_adb()
        self.report = DeviceReport(adb_available=bool(self.adb_path))
        self.check_vars: list[tk.BooleanVar] = []
        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_adb_status()

    def close(self):
        """Close the window, warning first while a conversion or restore is running."""
        if self.converter_tab.busy and not messagebox.askyesno(
                APP_NAME, "A step is still running. Stopping a restore can leave WhatsApp on the iPhone incomplete. Close anyway?",
                icon="warning", default="no"):
            return
        self.destroy()

    def _style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#f4f6fa")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", background="#f4f6fa", foreground="#172033", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"), foreground="#14213d")
        style.configure("Sub.TLabel", font=("Segoe UI", 10), foreground="#5c667a")
        style.configure("CardTitle.TLabel", background="#ffffff", font=("Segoe UI", 12, "bold"), foreground="#172033")
        style.configure("Value.TLabel", background="#ffffff", font=("Segoe UI", 10), foreground="#25324a")
        style.configure("TButton", font=("Segoe UI", 10), padding=(12, 8))
        style.configure("Accent.TButton", background="#176b54", foreground="#ffffff", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#10543f")])
        style.configure("TCheckbutton", background="#ffffff", font=("Segoe UI", 10), foreground="#25324a")
        style.configure("TNotebook", background="#f4f6fa", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 8), font=("Segoe UI", 10, "bold"))

    def _build(self):
        outer = ttk.Frame(self, padding=(24, 20))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 16))
        ttk.Label(header, text="WhatsApp Transfer Companion", style="Title.TLabel").pack(anchor="w")
        ttk.Label(header, text="Move WhatsApp history from Android to iPhone: the official transfer, or an unofficial conversion.", style="Sub.TLabel").pack(anchor="w", pady=(4, 0))

        warning = tk.Frame(outer, bg="#fff4dc", padx=14, pady=10, highlightthickness=1, highlightbackground="#f0d79d")
        warning.pack(fill="x", pady=(0, 16))
        tk.Label(warning, text="IMPORTANT", bg="#fff4dc", fg="#875800", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        tk.Label(warning, text="Try the official transfer first; it replaces the WhatsApp history on the iPhone. If it fails, the Convert chats tab adds the Android history to a copy of an iPhone backup. That route is unofficial and can fail: keep a full iPhone backup and do not touch the Android phone until you have checked the result.", bg="#fff4dc", fg="#654a1a", font=("Segoe UI", 9), wraplength=800, justify="left").pack(anchor="w", pady=(3, 0))

        footer = ttk.Frame(outer)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)
        self.device_tab = ttk.Frame(self.notebook, padding=16)
        self.guide_tab = ttk.Frame(self.notebook, padding=16)
        self.notebook.add(self.device_tab, text="Device checks")
        self.notebook.add(self.guide_tab, text="Official transfer")
        self.converter_tab = ConverterTab(self.notebook, find_adb, self.install_adb)
        self.notebook.add(self.converter_tab, text="Convert chats")
        self.notebook.select(self.converter_tab)
        self._build_device_tab()
        self._build_guide_tab()

        ttk.Label(footer, text="Everything stays on this PC • Android is only read", style="Sub.TLabel").pack(side="left")
        ttk.Button(footer, text="Official WhatsApp instructions ↗", command=lambda: self.open_url(WHATSAPP_HELP)).pack(side="right")

    def _card(self, parent, title):
        card = ttk.Frame(parent, style="Card.TFrame", padding=14)
        card.pack(fill="x", pady=(0, 12))
        ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        return card

    def _build_device_tab(self):
        card = self._card(self.device_tab, "Android connection")
        self.adb_status = ttk.Label(card, text="", style="Value.TLabel")
        self.adb_status.pack(anchor="w")
        self.device_status = ttk.Label(card, text="Device: not checked", style="Value.TLabel")
        self.device_status.pack(anchor="w", pady=(5, 0))
        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill="x", pady=(12, 0))
        ttk.Button(actions, text="Check Android phone", style="Accent.TButton", command=self.check_device).pack(side="left")
        ttk.Button(actions, text="Install / locate ADB", command=self.install_adb).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Refresh", command=self.refresh_adb_status).pack(side="left", padx=(8, 0))

        details = self._card(self.device_tab, "Read-only device diagnostics")
        self.values = {}
        for label in ("Connection", "Android version", "Android SDK", "Battery", "Data partition storage", "WhatsApp installed", "WhatsApp version"):
            row = ttk.Frame(details, style="Card.TFrame")
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=label, style="Value.TLabel", width=25).pack(side="left")
            value = ttk.Label(row, text="Not checked", style="Value.TLabel")
            value.pack(side="left", fill="x", expand=True)
            self.values[label] = value

        note = self._card(self.device_tab, "If your phone is not detected")
        for item in [
            "Unlock Android and enable Developer options → USB debugging.",
            "Connect with a data-capable USB cable and select File transfer if prompted.",
            "Accept the 'Allow USB debugging' prompt on the phone.",
            "Install the manufacturer's USB driver if Windows does not detect the device.",
        ]:
            ttk.Label(note, text="• " + item, style="Value.TLabel", wraplength=780).pack(anchor="w", pady=2)

    def _build_guide_tab(self):
        intro = ttk.Frame(self.guide_tab)
        intro.pack(fill="x", pady=(0, 10))
        ttk.Label(intro, text="Follow each step in order. Tick a step only after you have completed it.", style="Sub.TLabel").pack(anchor="w")
        scroll_host = ttk.Frame(self.guide_tab)
        scroll_host.pack(fill="both", expand=True)
        canvas = tk.Canvas(scroll_host, background="#f4f6fa", highlightthickness=0)
        scrollbar = ttk.Scrollbar(scroll_host, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        checklist = ttk.Frame(canvas, style="Card.TFrame", padding=14)
        canvas_window = canvas.create_window((0, 0), window=checklist, anchor="nw")
        checklist.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(canvas_window, width=event.width))
        steps = [
            ("1. Protect the source", "Confirm the Android WhatsApp account opens and contains the conversations and media you need. Do not uninstall WhatsApp, clear its data, or reset Android."),
            ("2. Understand the replacement", "The iPhone's current WhatsApp history will be replaced. This route cannot merge histories. Save anything important from the iPhone WhatsApp account before proceeding."),
            ("3. Prepare both phones", "Update WhatsApp, charge both phones, keep them nearby and on a stable Wi-Fi connection. Use the same phone number. Follow the latest WhatsApp eligibility requirements."),
            ("4. Prepare WhatsApp on iPhone", "If WhatsApp is already registered on iPhone, uninstall and reinstall it. Do not verify/register the number yet. This does not require erasing or factory-resetting the iPhone."),
            ("5. Start transfer on Android", "Open WhatsApp → Settings → Chats → Transfer chats → Start (menu wording may vary by version). Follow the prompts."),
            ("6. Connect using the iPhone flow", "Use the iPhone WhatsApp transfer flow to scan the QR code shown by Android, then follow the on-screen connection instructions."),
            ("7. Keep the transfer running", "Keep both devices unlocked, nearby, powered, and in WhatsApp. Do not interrupt the process. Wait for WhatsApp to report completion."),
            ("8. Register on iPhone", "Complete WhatsApp setup on iPhone using the same phone number, then allow the import to finish."),
            ("9. Verify before retiring Android", "Check old and recent chats, group chats, photos, videos, documents, and voice messages. Keep Android unchanged until you are satisfied."),
        ]
        for title, description in steps:
            var = tk.BooleanVar(value=False)
            self.check_vars.append(var)
            line = ttk.Frame(checklist, style="Card.TFrame")
            line.pack(fill="x", pady=5)
            ttk.Checkbutton(line, text=title, variable=var).pack(anchor="w")
            ttk.Label(line, text=description, style="Value.TLabel", wraplength=770, justify="left").pack(anchor="w", padx=(28, 0), pady=(2, 0))
        buttons = ttk.Frame(self.guide_tab)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Open WhatsApp help ↗", command=lambda: self.open_url(WHATSAPP_HELP)).pack(side="left")
        ttk.Button(buttons, text="Open Apple Move to iOS ↗", command=lambda: self.open_url(MOVE_TO_IOS)).pack(side="left", padx=8)
        ttk.Button(buttons, text="Export diagnostic report", command=self.export_report).pack(side="right")

    def refresh_adb_status(self):
        self.adb_path = find_adb()
        self.report.adb_available = bool(self.adb_path)
        if self.adb_path:
            self.adb_status.configure(text=f"ADB found: {self.adb_path}")
            try:
                output = AdbClient(self.adb_path).run("devices")
                rows = [line.strip() for line in output.splitlines()[1:] if line.strip()]
                self.device_status.configure(text="ADB device list: " + (", ".join(row.split()[-1] for row in rows) if rows else "no devices attached"))
            except Exception as exc:
                self.device_status.configure(text=f"ADB error: {exc}")
        else:
            self.adb_status.configure(text="ADB not found. The transfer guide works without it.")
            self.device_status.configure(text="Device: connect Android and install Platform Tools for diagnostics.")
        self.values["Connection"].configure(text="Not checked")

    def check_device(self):
        self.adb_path = find_adb()
        if not self.adb_path:
            messagebox.showwarning("ADB not found", "Install Android Platform Tools using the button below, then restart or refresh this app.")
            return
        try:
            self.report = AdbClient(self.adb_path).inspect()
            self.report.adb_available = True
            mapping = {
                "Connection": "Authorized",
                "Android version": self.report.android_release,
                "Android SDK": self.report.sdk_level,
                "Battery": self.report.battery,
                "Data partition storage": self.report.storage,
                "WhatsApp installed": self.report.whatsapp_installed,
                "WhatsApp version": self.report.whatsapp_version,
            }
            for key, value in mapping.items():
                self.values[key].configure(text=value)
            self.device_status.configure(text="Android device authorized and inspected successfully.")
            if self.report.whatsapp_installed != "Yes":
                messagebox.showwarning("WhatsApp not detected", "WhatsApp package was not found on the connected Android phone. Confirm that the correct phone/profile is connected.")
        except PermissionError as exc:
            self.device_status.configure(text="Android is connected but ADB authorization is pending.")
            messagebox.showwarning("Authorize this computer", str(exc))
        except Exception as exc:
            self.device_status.configure(text=f"Could not inspect device: {exc}")
            messagebox.showerror("Device check failed", str(exc))

    def install_adb(self):
        resource_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        script = resource_root / "scripts" / "install-platform-tools.ps1"
        if not script.exists():
            messagebox.showinfo("Install ADB", f"Download official Android Platform Tools from:\n{PLATFORM_TOOLS}")
            self.open_url(PLATFORM_TOOLS)
            return
        try:
            subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)])
            messagebox.showinfo("Platform Tools installer", "A PowerShell window has opened. When it finishes, continue here.")
        except Exception as exc:
            messagebox.showerror("Could not start installer", str(exc))

    def export_report(self):
        data = {
            "application": APP_NAME,
            "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "privacy_note": "No chat, media, phone number, account identifier, or ADB serial number is collected.",
            "device_checks": asdict(self.report),
            "transfer_checklist": [
                {"step": index + 1, "completed": var.get()}
                for index, var in enumerate(self.check_vars)
            ],
            "limitations": [
                "The official transfer is performed by WhatsApp on the phones.",
                "The Convert chats tab is unofficial and is not covered by this report.",
            ],
        }
        data["device_checks"]["connected"] = bool(self.report.connected)
        path = filedialog.asksaveasfilename(
            title="Save privacy-conscious diagnostic report",
            defaultextension=".json",
            filetypes=[("JSON report", "*.json")],
            initialfile="whatsapp-transfer-diagnostics.json",
        )
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            messagebox.showinfo("Report saved", f"Diagnostic report saved to:\n{path}")
        except OSError as exc:
            messagebox.showerror("Could not save report", str(exc))

    @staticmethod
    def open_url(url: str):
        webbrowser.open_new_tab(url)


if __name__ == "__main__":
    try:
        TransferCompanion().mainloop()
    except Exception as error:
        messagebox.showerror(APP_NAME, f"The application encountered an unexpected error:\n{error}")
        raise
