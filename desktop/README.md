# Aegis Desktop

<img src="../frontend/public/brand/aegis-union-icon.svg" width="64" height="64" alt="Aegis Union app icon">

**0.1.0-6 · Ubuntu 24.04 amd64 · One encrypted vault per Linux profile**

Use Aegis from the application menu without starting a browser or server.
[Start here](START-HERE.txt) covers first use and recovery. See the
[desktop release notes](../docs/releases/desktop-v0.1.0-6/README.md) for the
tested build, limitations and checksum. The [web application](../README.md#quick-start)
has a separate database and release cycle.

## Install for the first time

The installer is `aegis-desktop_0.1.0-6_amd64.deb`. Use a trusted copy of
the package or [build one from source](#build-from-the-aegis-root).
A GitHub source ZIP is not an installer. There is no auto-update service.

1. Check Ubuntu and CPU architecture with `lsb_release -ds` and
   `dpkg --print-architecture`. This build needs Ubuntu 24.04 and `amd64`.
2. From the package folder, run `sha256sum aegis-desktop_0.1.0-6_amd64.deb`.
   Compare it to the [published digest](../docs/releases/desktop-v0.1.0-6/SHA256SUMS).
   An exact match checks the file against that record. The installer is unsigned.
3. Open the package with App Center or run the following command in that folder.

```bash
sudo apt install ./aegis-desktop_0.1.0-6_amd64.deb
```

Open **Activities → Aegis** as your regular user. Verify the version with
`aegis-desktop --version`. On a new profile, choose the ledger currency
and create a passphrase. If you expected an existing vault and see **Create
your vault**, close the window. Check your Linux account and data directory
before creating anything.

## Upgrade an existing installation

**Back up while unlocked and close all Aegis windows before updating.**
Keep the backup and passphrase separately. Record a familiar balance,
transaction, budget and date to check after reopening.

| How the current copy was installed | How to update |
| --- | --- |
| APT or App Center | Use the installation command above with the newer package. |
| Per-user trial under `~/.local/opt/aegis-desktop` | Follow the [per-user update guide](PER-USER.md). The launcher uses the `current` link. |

Use `command -v aegis-desktop` to check which launcher wins. On a machine
with both methods, a user-local command and menu entry can shadow the
system copy. Switching versions leaves the data directory in place.
The tested direct upgrade is `0.1.0-4` to `0.1.0-6`, which share the same
vault schema. Other predecessors need their own compatibility check.

After unlocking, compare the recorded values. If they differ, stop entering
data. Preserve both files and follow the recovery steps below.

## Back up, restore or remove

- **Back up** or **Ctrl+B** creates an encrypted copy. Save to a new filename
  on a private local filesystem. Keep a second copy on a trusted separate drive.
- **Lock** or **Ctrl+L** returns to the lock screen. Choose **Restore from
  backup**, select a trusted `.aegis` file and enter the passphrase used
  when that backup was made. Check the filename before confirming.
- Restore replaces the active vault. The prior file is retained as
  `before-restore-*.aegis` when a vault existed. Preserve both files
  until you have checked balances and records. A restore never combines files.
- The default vault is `~/.local/share/aegis-desktop/personal.aegis`.
  A custom `XDG_DATA_HOME` changes the base directory. Keep that directory
  private to your Linux account. An export lacks the full vault contents.
- Removing the system package with `sudo apt remove aegis-desktop` leaves
  the user profile in place. Per-user copies are managed separately.
  Never point an older program at a live vault that has been migrated.

## Desktop and server versions

The `desktop-v0.1.0-6` tag identifies the Linux edition. It does not trigger
the server container publication workflow. The package has no online AI,
bank synchronization, LINE capture or payments. Personal cash planning
uses its own accounts and opening balances. A web account, database dump
or ordinary SQLite file cannot be opened as a desktop vault.

See the [design and validation record](../docs/design/019-linux-desktop.md)
for the application boundary. The packaged build records the exact source
revision and file digests. Later updates to the documentation can change
the Git tree without changing the executable payload.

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
Currency and budget fixes are shared with the project. The build reads the
project locks and installs desktop dependencies only in its staging directory.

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
