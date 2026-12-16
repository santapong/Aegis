# Update the per-user Ubuntu trial

Use this procedure only for the existing **0.1.0-4 per-user trial** with
the launcher, menu entry and icon already installed. For a new computer
or an APT installation, use the [standard guide](README.md).

## Before switching

1. Unlock Aegis and use **Back up**. Check that the encrypted file exists.
   Keep the passphrase separate. On an empty profile there is no vault to back up.
2. Close every Aegis window. Do not reopen one until the switch is complete.
3. Run `command -v aegis-desktop`. It should resolve to `~/.local/bin/aegis-desktop`.
   Run `aegis-desktop --version`. If it already says `0.1.0-6`, the update is complete.
4. Check that the package is for Ubuntu 24.04 amd64. The following commands use
   the existing GTK, WebKitGTK and Python installation. Extracting a package
   this way does not install missing system dependencies.

## Switch the program

Run the block with Bash in the folder containing the verified installer.
It checks the package, takes the same directory lock as the app, stages the new
files beside the old ones and then replaces only the launcher link. A mismatch
before the switch leaves the current version active. The command will stop if
the target directory already exists.

```bash
(
  set -euo pipefail
  umask 077
  base="$HOME/.local/opt/aegis-desktop"
  data="${XDG_DATA_HOME:-$HOME/.local/share}/aegis-desktop"
  deb="aegis-desktop_0.1.0-6_amd64.deb"
  test "$(dpkg --print-architecture)" = amd64
  test "$(readlink "$base/current")" = 0.1.0-4
  test "$(command -v aegis-desktop)" = "$HOME/.local/bin/aegis-desktop"
  test "$(aegis-desktop --version)" = "Aegis Desktop 0.1.0-4"
  test ! -e "$base/0.1.0-6" && test ! -L "$base/0.1.0-6" || exit 1
  test -d "$data" && test ! -L "$data" || exit 1
  exec 9<"$data"
  flock -n 9
  echo "e8ea91ebe94e52e0a0fbd8013166c42c4f10ee138d73530fa584650282094fd3  $deb" | sha256sum -c -
  stage=$(mktemp -d "$base/.update.XXXXXXXX")
  dpkg-deb --extract "$deb" "$stage/program"
  test "$("$stage/program/usr/bin/aegis-desktop" --version)" = "Aegis Desktop 0.1.0-6"
  mv -T "$stage/program" "$base/0.1.0-6"
  ln -s 0.1.0-6 "$stage/current"
  mv -Tf "$stage/current" "$base/current"
  rmdir "$stage"
  aegis-desktop --version
)
```

## Reopen and verify

Launch **Aegis** from Activities. Compare a familiar transaction, a budget
and the net amount for the same month. A change of account, currency or
month can change what you see. Stop if any record is missing.

## Recovery

The prior program remains under `~/.local/opt/aegis-desktop/0.1.0-4`.
If the new program cannot start, leave the data folder alone. Close Aegis
and preserve the current vault and its backup. For this specific pair,
which share a schema, you can restore the program link while the app is closed.

```bash
(
  set -euo pipefail
  base="$HOME/.local/opt/aegis-desktop"
  test "$(readlink "$base/current")" = 0.1.0-6
  test "$("$base/0.1.0-4/usr/bin/aegis-desktop" --version)" = "Aegis Desktop 0.1.0-4"
  exec 9<"${XDG_DATA_HOME:-$HOME/.local/share}/aegis-desktop"
  flock -n 9
  stage=$(mktemp -d "$base/.rollback.XXXXXXXX")
  ln -s 0.1.0-4 "$stage/current"
  mv -Tf "$stage/current" "$base/current"
  rmdir "$stage"
  aegis-desktop --version
)
```

Switching the program link never restores an earlier balance. If a file or
balance also needs recovery, read [vault recovery](README.md#back-up-restore-or-remove)
before replacing anything. Preserve any newer records. Keep the data directory
and the installer out of Git.
