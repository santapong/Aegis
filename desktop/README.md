# Aegis Desktop

<img src="../frontend/public/brand/aegis-union-icon.svg" width="64" height="64" alt="Aegis Union app icon">

Open the [installation and recovery guide](START-HERE.txt) for the personal
Ubuntu 24.04 amd64 build. The package is local and unsigned. There is no store
publication or automatic update channel. The [design and validation record](../docs/design/019-linux-desktop.md)
tracks decisions and evidence. The [web deployment](../README.md) remains separate.

## Desktop and server versions

The packaging revision increments independently of the website. The
0.1.0-6 candidate uses the same vault schema as 0.1.0-4. Its verification
uses real GTK and SQLCipher on a synthetic profile. Upgrading the app
does not import a web database. Back up first, then use the same installation
method to update. A user-local menu entry takes precedence over a system
menu entry with the same desktop ID.

## Runtime

GTK 4 owns the application, window, keyboard accelerators, file dialogs and
single-instance activation. WebKitGTK 6 displays a bundled React client with
local fonts and the existing Aegis artwork. Only the private app origin can
load screens. No browser, listening socket, Next.js server, Docker, cloud
login or local Node installation is required to run it.

The desktop dispatcher sends requests to selected FastAPI routers in process.
The package maps [owner.py](native/owner.py) to its own backend/app/auth.py.
An unlocked SQLCipher connection and the single active owner must match the
current database session. The server authentication module, online providers
and payment routes are excluded. The original web authentication stays in the
checkout. A new ephemeral view replaces the old view when locked. Appearance
and navigation choices in that view are temporary.

Aegis creates a private, versioned SQLCipher file in the Linux data directory.
A single worker serializes database requests. The app rejects a second owner,
a second writer, an incompatible revision and a corrupt backup. Backups use
an immediate transaction and a verified copy of the encrypted file. Restore
checks a private candidate and retains the prior file before switching. This
edition requires its matching Alembic revision. Test migrations against
populated copies before supporting a different revision.

The vault and backups use a 512 MiB copy limit. Choose a local filesystem
that supports private file permissions and hard links. The personal ledger
uses one currency. Cash planning is separate. CSV import accepts up to 2,000
rows per batch under 1 MiB including multipart framing. Review the entire
preview. Repeated imports are additive. Exports are unencrypted. Narrow the
date range for a CSV above 50,000 rows or any export above 8 MiB.

## Build from the Aegis root

Use an executable temporary directory with available space on Ubuntu 24.04
amd64. The build needs Git, Python 3.12, uv, Node 24, npm, desktop-file-utils
and dpkg-dev. Use the system Python for GTK introspection. The build script
selects application sources from this checkout, including non-ignored
working files. It excludes environment files and local databases. The
package contains the actual input digests under usr/share/doc/aegis-desktop.

```sh
/usr/bin/python3 -IB desktop/build.py "$HOME/Downloads/Aegis-Desktop-0.1.0-6"
```

Use a new output folder for a repeat build. The builder refuses to overwrite
an existing installer. Node is used only to compile the React bundle in a
private staging directory. npm ci uses desktop/package-lock.json. Python
wheels are pinned and hash-checked against desktop/requirements.lock.
[manifest.py](manifest.py) derives the web build manifest and base constraints.
Currency and budget fixes are shared with the project. Online server
dependencies and both original project locks are unchanged.

To refresh desktop-only pins intentionally, review the generated inputs
and changes before rebuilding.

```sh
work=$(mktemp -d)
python3 -IB desktop/manifest.py "$work"
cp desktop/requirements.in desktop/package-lock.json "$work/"
(
  cd "$work" || exit 1
  npm install --package-lock-only --ignore-scripts --no-audit --no-fund
  uv pip compile --no-config --only-binary=:all: --python /usr/bin/python3 \
    --generate-hashes --no-header -c constraints.txt requirements.in -o requirements.lock
)
```

## Check an installer

Use an isolated display, temporary test home and a bounded process budget.
For an X11 test without a physical display, run each GTK command under
`env -u WAYLAND_DISPLAY GDK_BACKEND=x11 xvfb-run -a -s '-screen 0 1400x960x24 -nolisten tcp'`.
This requires Xvfb and xauth. Extra verification tools include
poppler-utils, fakeroot and dbus-run-session. All supplied tests use
disposable profiles and fictional data. None is part of the installer.

```sh
deb="$HOME/Downloads/Aegis-Desktop-0.1.0-6/aegis-desktop_0.1.0-6_amd64.deb"
stage=$(mktemp -d)
dpkg-deb --info "$deb"
dpkg-deb --extract "$deb" "$stage/app"
app="$stage/app/usr/lib/aegis-desktop"
desktop-file-validate "$stage/app/usr/share/applications/dev.draveniq.Aegis.desktop"
apt-get --simulate install "$deb"
/usr/bin/python3 -IB desktop/tests/data.py "$app"
/usr/bin/python3 -IB desktop/tests/launcher.py "$stage/app"
/usr/bin/python3 -IB desktop/tests/window.py "$app" "$stage/shots"
GDK_DEBUG=no-portals GTK_USE_PORTAL=0 GSETTINGS_BACKEND=memory \
  /usr/bin/python3 -IB desktop/tests/chooser.py "$app"
```

The main window suite substitutes file selection and exercises the remaining
flow against real screens, routes and storage. The separate chooser test
uses GTK's in-process dialog and its own destination. It cannot operate a
separate desktop portal. Use a private session bus and a disposable XDG home
for launcher testing. With two trusted local builds, run
`/usr/bin/python3 -IB desktop/tests/upgrade.py OLD.deb NEW.deb`.
It uses a throwaway dpkg root, copies installed-package status for dependency
checks and verifies record equality. A clean OS installation and owner
acceptance are separate checks.
