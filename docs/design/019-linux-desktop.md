# 019 · Aegis Desktop for Linux

**Status** [Desktop 0.1.0-6](../releases/desktop-v0.1.0-6/README.md) for Ubuntu 24.04 amd64. The desktop
package has its own version and installation path. Publishing, changing a
server schema in production and moving existing financial data are separate
operations.

## Job and acceptance

Open Aegis from Applications, unlock a private local ledger, record income
and expenses, check totals and restore a backup. Use one owner per Linux
profile and one currency per ledger. A shared phone ledger would require a
different design. See the [build and test commands](../../desktop/README.md)
and [user guide](../../desktop/START-HERE.txt).

## Decision

| Option | Consequence |
| --- | --- |
| Open a hosted site in an app window | Still requires a running server and network access. |
| Package Next.js and a loopback server | Preserves routing but adds a Node runtime and a listening service. |
| GTK 4, WebKitGTK 6, bundled React, in-process FastAPI | Selected. Reuses money screens and business rules, with a small platform boundary for navigation, storage and file operations. |
| Separate implementation in a native toolkit | Duplicates money logic and increases the cost of keeping fixes in sync. |

```mermaid
flowchart LR
  U[Owner] -->|Unlock and enter records| W[GTK window and ephemeral WebKit view]
  W -->|Private URI scheme| D[Desktop dispatcher]
  D -->|In-process ASGI| F[Selected Aegis routers]
  F -->|SQLAlchemy| V[(SQLCipher vault)]
  D -->|Verified snapshot or restore| B[(Encrypted backup)]
```

The package uses the Union mark, Horizon themes and local Thai and Latin
fonts. The shell exposes ledger entries, budgets, reports, savings, debts,
manual investments, trips, plans, money views and cash planning. Cash
workspaces have their own opening balances. There is no bank sync, AI key
entry, online account, billing or LINE connection. Only explicitly exported
reports and configuration files leave the encrypted store as readable files.

## Boundaries and recovery

The packaging allowlist binds `desktop/native/owner.py` to the desktop
copy of `app.auth`. It resolves an active owner using the same unlocked
database connection as the request. It cannot accept an identity from the
client. The web server keeps its separate authentication module.

The desktop uses the original Alembic history and the supplied-connection
hook. The initial desktop vault already carries revision `c20261214001`.
The tables introduced by that revision are part of the compatibility
contract. The desktop does not expose an agent API. Future versions must
check the old database and test migration on a copy before accepting a
different revision. The app rejects an unsupported revision, wrong
passphrase or damaged backup, and retains a recovery copy on replacement.
Back up before installing an update. If reopening yields different records,
stop entering data and keep both copies for comparison.

The [cloud schema check](../deployment/vercel.md#step-3--database-preparation-and-upgrades)
uses the same reviewed revision. A desktop install has no authority to
migrate the server database. Cloud upgrades require a separate release
decision and an explicit target.

## Review cases

- Enter 1,000 income and 125.25 expense under the same category. Net must be
  874.75 and the spending breakdown must show only 125.25. Restore the
  backup after another 10-unit import and check the newer vault is retained.
- Compare split-month, overlapping and trip-specific budgets. Count a
  matching entry once overall, including when a second entry has equal value.
- Reject the entire CSV batch on an invalid row. Load all 503 same-day
  entries without duplicates and check local dates just after midnight.
- Rehearse an in-place package update on synthetic data. Compare owner,
  transaction, tag, budget, savings goal, settings and view identities
  before and after. Check removal and reinstall against the retained profile.
- Run the GTK window tests on an isolated display. The main suite supplies
  file choices. The chooser suite exercises GTK's own file dialog. Treat a
  separate desktop portal and an end-user installation as distinct checks.
