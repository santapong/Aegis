# Aegis Desktop 0.1.0-6

16 December 2026 · Ubuntu 24.04 · amd64 · [Pull request #54](https://github.com/santapong/Aegis/pull/54)

Open Aegis from Activities and keep a personal ledger in an encrypted file.
No web server, Docker stack or Aegis account is required.

## Install or update

| Item | Value |
| --- | --- |
| Desktop release tag | `desktop-v0.1.0-6` |
| Debian package | `aegis-desktop_0.1.0-6_amd64.deb` |
| Application ID | `dev.draveniq.Aegis` |
| Build source | [`c9cc33a`](https://github.com/santapong/Aegis/commit/c9cc33a2be39ef8ed0e83848e59b7b99ff329e24) |
| File size | 25,498,636 bytes |
| SHA-256 | `e8ea91ebe94e52e0a0fbd8013166c42c4f10ee138d73530fa584650282094fd3` |
| Signing | Unsigned local package. Verify its source and [digest](SHA256SUMS) before installation. |

Use [the Ubuntu guide](../../../desktop/README.md) or the
[per-user update procedure](../../../desktop/PER-USER.md). The verified
installer was built from the commit above before the release guides were
updated. The source tag also contains those documentation changes. A
source archive requires a build. An independently rebuilt package can
have different bytes and must be verified separately.

For an existing install, **back up before updating**. The direct update
from `0.1.0-4` uses the same vault schema. Close Aegis, use the same
installation method, run `aegis-desktop --version` and reopen it.
Compare a known balance, transaction and budget. Stop and preserve both
files if the records differ. See [recovery](../../../desktop/README.md#back-up-restore-or-remove).

## What this edition includes

- Local income, expenses, budgets, reports, savings, debts, trips, plans,
  manual investments, saved money views and separate cash planning.
- A native window with local Thai and Latin fonts, light and dark themes,
  an encrypted SQLCipher vault, manual locking and a 15-minute idle lock.
- Encrypted backup and restore with retention of the prior vault. A readable
  CSV or PDF export cannot replace the encrypted backup.
- Corrected spending for overlapping limits and date windows, stable
  pagination, signed refunds in money views and calendar-aware forecasts.

Desktop has no online AI, bank synchronization, external quote feed, LINE
capture, hosted login, MCP server or payment processing. The server release
line and production database are independent. A desktop tag does not publish
web containers or trigger a server schema upgrade.

## Verification

| Check | Result |
| --- | --- |
| Installer | Metadata, launcher, icon, simulated APT install and 353 source digests checked on Ubuntu 24.04 amd64 |
| Direct upgrade | Disposable dpkg root, encrypted fixture and stable records verified across `0.1.0-4` to `0.1.0-6`, removal and reinstall |
| Offline use | Eight storage and data cases, six GTK window scenarios, native chooser and single-instance activation passed on an isolated display with IP networking denied |
| Reporting | Income 1,000.00 and expense 125.25 yielded 874.75. After a 10.00 import, restoring the backup recovered 874.75 and retained the newer file. |
| Shared backend | 392 tests passed with SQLite and dedicated PostgreSQL databases. [Hosted checks on the build source](https://github.com/santapong/Aegis/actions/runs/49825038662) passed all six jobs. |

The [example overview](overview.png) shows the synthetic profile created by the
[desktop test](../../../desktop/tests/window.py). Tests used synthetic profiles. They do not establish recovery of any
particular owner's data or a fresh installation on every Ubuntu variant.
The dependency audit covers the pinned package dependencies at build time.
Repository lint and deprecation warnings remain. Review the [test procedure](../../../desktop/README.md#check-an-installer)
and [design](../../design/019-linux-desktop.md) before extending support.

## Verify a downloaded kit

Place the package and [SHA256SUMS](SHA256SUMS) together and run
`sha256sum -c SHA256SUMS`. For source verification, extract the package
and check its inventory from a clean checkout of the exact build commit.

```bash
stage=$(mktemp -d)
dpkg-deb -x ./aegis-desktop_0.1.0-6_amd64.deb "$stage/app"
head -1 "$stage/app/usr/share/doc/aegis-desktop/SOURCE.sha256"
# From the Aegis checkout at c9cc33a, in this same shell
sha256sum -c "$stage/app/usr/share/doc/aegis-desktop/SOURCE.sha256"
```

Share only the version, platform and steps with fictional amounts when
reporting an issue. Never post a vault, statement, backup or passphrase.
