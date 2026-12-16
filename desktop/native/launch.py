#!/usr/bin/python3 -IB
"""Aegis' native Linux entry point. No browser, dev server or persistent service."""
import os
from pathlib import Path
import resource
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "vendor"), str(ROOT / "backend"), str(ROOT)]
os.umask(0o077)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
os.environ["OPENBLAS_NUM_THREADS"] = "1"


def main():
    if sys.argv[1:] == ["--version"]:
        print("Aegis Desktop", (ROOT / "VERSION").read_text().strip())
        return 0
    if os.getuid() == 0:
        print("Open Aegis as your regular Linux user.", file=sys.stderr)
        return 1
    from gi.repository import GLib
    from window import Aegis
    GLib.set_application_name("Aegis")
    GLib.set_prgname("dev.draveniq.Aegis")
    base = Path(GLib.get_user_data_dir())
    if not base.is_absolute():
        base = Path.home() / ".local/share"
    return Aegis(ROOT, base / "aegis-desktop").run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
