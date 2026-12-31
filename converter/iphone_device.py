"""Start `scripts/iphone_tool.py` in a separate Python process."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import ConversionError


def _python() -> str:
    if not getattr(sys, "frozen", False):
        return sys.executable
    found = shutil.which("python") or shutil.which("py")
    if not found:
        raise ConversionError("Python with pymobiledevice3 is needed to talk to the iPhone. See the README.")
    return found


def _run(args: list[str], password: str, progress) -> list[str]:
    script = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "scripts" / "iphone_tool.py"
    process = subprocess.Popen(
        [_python(), str(script), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = []
    with process:
        try:
            process.stdin.write(password + "\n")
            process.stdin.close()
        except OSError:
            pass  # The tool already stopped; its own message below explains why.
        for line in process.stdout:
            line = line.rstrip()
            if line:
                lines.append(line)
                progress(line)
    if process.returncode:
        error = next((line for line in reversed(lines) if line.startswith("ERROR: ")), None)
        raise ConversionError(error.removeprefix("ERROR: ") if error else "The iPhone tool failed: " + "\n".join(lines[-5:]))
    return lines


def backup_iphone(folder: Path, progress=lambda text: None) -> Path:
    """Make a full backup of the connected iPhone and return its folder."""
    lines = _run(["backup", str(folder)], "", progress)
    result = next((line.removeprefix("BACKUP: ") for line in lines if line.startswith("BACKUP: ")), None)
    if result is None or not (Path(result) / "Manifest.db").is_file():
        raise ConversionError("The iPhone backup did not finish. Keep the iPhone unlocked and try again.")
    return Path(result)


def restore_iphone(backup: Path, password: str = "", progress=lambda text: None) -> None:
    """Restore a WhatsApp-only backup made by `pipeline.convert` to the iPhone it came from.

    :raises ConversionError: if the folder was not made by the converter or the restore fails.
    """
    if backup.parent.name not in ("converted", "original") or not backup.parent.parent.name.startswith("conversion-"):
        raise ConversionError("Choose the device folder inside 'converted' or 'original' of a conversion result.")
    if not (backup / "Manifest.db").is_file():
        raise ConversionError(f"Not a finished backup: {backup}")
    _run(["restore", str(backup.parent), backup.name], password, progress)
