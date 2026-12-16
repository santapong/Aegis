"""Start the package's own .desktop entry in a private session bus and throwaway home."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

prefix = Path(sys.argv[1]).resolve(strict=True)
if len(sys.argv) == 2:
    with tempfile.TemporaryDirectory(prefix="aegis-launch-") as td:
        # No activation of system portal, keyring, or GVFS services on a test bus.
        config = Path(td) / "session.conf"
        config.write_text(f"""<busconfig>
  <type>session</type><listen>unix:tmpdir={td}</listen>
  <policy context="default"><allow user="{os.getuid()}"/>
    <allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/>
  </policy>
</busconfig>""")
        env = dict(os.environ, HOME=td, XDG_DATA_HOME=td + "/.local/share",
                   GTK_USE_PORTAL="0", GDK_DEBUG="no-portals", GIO_USE_VFS="local",
                   XDG_RUNTIME_DIR=td,
                   XDG_CONFIG_HOME=td + "/.config", XDG_CACHE_HOME=td + "/.cache",
                   GSETTINGS_BACKEND="memory", GTK_A11Y="none", NO_AT_BRIDGE="1",
                   PATH=str(prefix / "usr/bin") + ":/usr/bin:/bin")
        # Keep Wayland's socket reachable when we change XDG_RUNTIME_DIR.
        # X11 and isolated Xvfb runs need only DISPLAY and XAUTHORITY.
        if os.environ.get("WAYLAND_DISPLAY") and env.get("GDK_BACKEND") != "x11":
            env["WAYLAND_DISPLAY"] = str(Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"])
        else:
            env.pop("WAYLAND_DISPLAY", None)
        subprocess.run(["dbus-run-session", "--config-file=" + str(config), "--", sys.executable, "-IBu", __file__,
                        str(prefix), td], env=env, timeout=30, check=True)
    sys.exit()

from gi.repository import Gio, GLib

app_id = "dev.draveniq.Aegis"
data = Path(sys.argv[2]) / ".local/share/aegis-desktop"
assert Path(sys.argv[2]).name.startswith("aegis-launch-") and __debug__
entry = Gio.DesktopAppInfo.new_from_filename(str(prefix / "usr/share/applications" / (app_id + ".desktop")))
assert entry and entry.get_executable() == "aegis-desktop"
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)


def process():
    try:
        result = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                               "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                               GLib.Variant("(s)", (app_id,)), GLib.VariantType.new("(u)"),
                               Gio.DBusCallFlags.NONE, 1000, None)
        return result.unpack()[0]
    except GLib.Error:
        return None


assert process() is None
assert entry.launch([], None)
for _ in range(120):
    pid = process()
    if pid and data.is_dir():
        break
    time.sleep(0.1)
assert pid and data.is_dir()
time.sleep(2)
assert process() == pid
actions = bus.call_sync(app_id, "/dev/draveniq/Aegis", "org.gtk.Actions", "List",
                        None, None, Gio.DBusCallFlags.NONE, 2000, None)
assert "lock" in actions.unpack()[0]
assert not (data / "personal.aegis").exists()
assert entry.launch([], None)
time.sleep(1)
assert process() == pid
print("PASS desktop entry, registered app, single instance, no automatic vault")
# Only the uninitialized test app on our private bus. The normal close/reopen
# flow is covered separately with the GTK application object.
os.kill(pid, signal.SIGTERM)
