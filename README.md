<img src="frontend/public/brand/aegis-union-icon.svg" alt="Aegis Union" width="64" height="64">

# Aegis

Record daily income and spending, plan for upcoming bills and check a budget against actual purchases. Choose where the records live before you start.

| | Aegis Desktop | Aegis web application |
| --- | --- | --- |
| Best for | One person using an Ubuntu computer | People using a hosted or self-managed service |
| Open | **Activities → Aegis** | A browser connected to a running deployment |
| Records | One encrypted local vault per Linux profile | An account on the configured server database |
| Access | Vault passphrase, no cloud login | Email and password or configured Google sign-in |
| Connections | Works offline. Manual prices, CSV import and local exports | Optional AI, market data, payments, LINE and MCP, subject to configuration |
| Start | [Ubuntu 24.04 amd64 guide](desktop/README.md) | [Web setup](#quick-start) · [Operator guide](docs/deployment/README.md) |

**Desktop 0.1.0-6** has its own [release notes and checksum](docs/releases/desktop-v0.1.0-6/README.md). The latest numbered server release is [v1.5.0](docs/releases/2026-10-25-v1.5.0/RELEASE_NOTES.md). The [changelog](CHANGELOG.md) distinguishes desktop releases from web work on `develop`. Installing the desktop app does not move records from a web account or an older server.

## Ubuntu desktop

![Desktop overview with fictional Thai baht records, monthly totals and spending by category](docs/releases/desktop-v0.1.0-6/overview.png)

*Example ledger from the [synthetic desktop test](desktop/tests/window.py).*

1. Use the trusted `aegis-desktop_0.1.0-6_amd64.deb` and [check its SHA-256](docs/releases/desktop-v0.1.0-6/SHA256SUMS). The package is unsigned. A Git source archive needs a [local build](desktop/README.md#build-from-the-aegis-root).
2. For a new system installation, open the package in App Center. For an existing installation, **back up first**, close the app and use the [same installation method](desktop/README.md#upgrade-an-existing-installation).
3. Open **Aegis**. Unlock your existing vault or, on a new profile, choose one currency and set a passphrase of at least 12 characters. There is no online reset.
4. Use **Add transaction**. For example, income of 1,000.00 and spending of 125.25 in the same month produce a net of 874.75. Use a disposable profile for examples.
5. Choose **Back up** and save a separate encrypted copy. CSV and PDF files are readable exports. For a full restore, use the matching `.aegis` file and its original passphrase.

[First use and recovery](desktop/START-HERE.txt) · [CSV example](docs/tutorials/02-import-transactions.md) · [Offline design](docs/design/019-linux-desktop.md)

## Features

- **Personal ledger.** Record, search and categorize income and expenses. Compare budgets, review savings and debts and export reports. Refunds reduce spending on the posted ledger. A purchase covered by two limits counts once in combined spending.
- **Money views.** Start with an overview or a preset, then adjust filters, dates, widgets and layout. A view can display existing amounts without converting currencies. [Learn how views use your records](docs/tutorials/04-money-views.md).
- **Planning.** Use the calendar, timeline, trips and plans for future events. Cash planning has separate accounts, starting balances, reservations and commitments. A forecast is an estimate. It does not post a transaction.
- **Web integrations.** A configured AI agent can query data and propose a view, budget, goal or plan. The owner must confirm an action before it is saved. The [LINE workflow](docs/line-money-workflow.md) and [MCP server](#mcp-server-aegis-mcp) have separate setup and permission boundaries.

## Quick start

### Run the web app with Docker

From the repository root, with Docker Compose and Make installed, run the following for a new development instance.

```bash
make setup
make dev
```

`make setup` creates a root `.env` only when one does not already exist. Review the settings and port bindings before running Compose. The development stack uses PostgreSQL and Redis. Visit [the web app](http://localhost:3000/landing) or [the backend health endpoint](http://localhost:8000/api/health). Use `make down` to stop the stack. Preserve database volumes.

### Run the web app from source

Install Python 3.11 or 3.12, uv, Node.js, Bun and the system libraries for PDF support. Set up a private development environment using the [backend example](backend/.env.example). Native commands run from `backend/` and load its `.env`. Use a new development database and a private JWT signing secret. Keep deployment credentials out of the checkout.

```bash
cd backend
uv sync --locked --extra test --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

In a second terminal from the repository root, start the web client.

```bash
cd frontend
bun install --frozen-lockfile
bun run dev
```

For an existing production database, follow the [schema preparation procedure](docs/deployment/vercel.md#step-3--database-preparation-and-upgrades). A desktop release does not authorize a web migration.

### First-time user flow

Explore the fictional [demo](http://localhost:3000/demo) or open [registration](http://localhost:3000/register) on the running web instance. The server sets an HTTP-only `aegis_session` cookie. Start with [one expense](docs/tutorials/01-getting-started.md), set a budget or [import a CSV](docs/tutorials/02-import-transactions.md). Visit [the in-app guides](http://localhost:3000/docs) for more tasks.

### Enable AI features on the web

AI is optional. In **Settings**, choose a configured provider and model. Supported identifiers are `openai`, `anthropic`, `gemini`, `openrouter`, `groq`, `typhoon`, `ollama` and `custom`. Only the provider's configured destination may receive its saved credentials. Extra destinations for Custom and Ollama must be approved by the operator and run without those credentials.

Read the [AI guide](docs/tutorials/03-using-the-ai-assistant.md) before sharing financial context. A request may use several model calls. Check token usage, missing prices and the provider's billing terms. Review [the action and endpoint safeguards](docs/design/020-money-view-and-agent-safeguards.md) before enabling a gateway.

## Architecture at a glance

| Layer | Desktop | Web |
| --- | --- | --- |
| Window and screens | GTK 4, WebKitGTK 6, bundled React and local fonts | Next.js 15, React 19, TypeScript and Tailwind CSS |
| Request path | Private `aegis://app` origin, in-process FastAPI routes | Same-origin `/api` routing to FastAPI |
| Storage | SQLCipher, one owner and one writer | SQLAlchemy and Alembic. [Database choices](docs/databases.md) vary by feature |
| Work and cache | One serial vault worker, no shared cache | Optional Redis, background jobs and user-scoped caches |
| Reports | Local PDF and CSV | Server exports, subject to the hosting environment |

The [architecture guide](docs/architecture.md) covers authentication, money reads, deployment boundaries and the source layout. The [roadmap](ROADMAP.md) distinguishes released work and future plans.

## Keyboard shortcuts

Desktop supports **Ctrl+B** for backup and **Ctrl+L** to lock. In the web app, press **?** for shortcut help, **/** for search and **N** for a new transaction outside a text field.

## API docs

With `DEBUG=true` on a development server, see [Swagger UI](http://localhost:8000/api/docs) and [ReDoc](http://localhost:8000/api/redoc). The desktop application does not run an HTTP server.

## MCP server (aegis-mcp)

The web backend includes the **v2 stdio server** with 33 tools. They cover transactions, plans, budgets, trips, reports, optional AI, saved views, goals, debts, preferences and workspace setup. Some tools write immediately. The AI panel's approval flow does not apply to a direct MCP write.

A trusted client launches the process locally. Supply `AEGIS_USER_EMAIL` for an existing active user and the intended backend environment through the client's protected configuration. Check the database target and user before granting write access. Never point it at a desktop vault.

```bash
cd backend
uv run aegis-mcp --check
uv run aegis-mcp
```

The first command checks startup, user resolution and tool registration. The second starts the stdio server for an MCP client. Start with a read operation. For bulk setup, preview with `dry_run: true` and review the inputs before applying them. [MCP and provider design](docs/design/016-config-driven-views-mcp-openai.md)

## Testing

```bash
(cd backend && uv run --extra test --extra dev pytest -q)
(cd frontend && bunx tsc --noEmit && bun ../scripts/verify-cash-client-session.mjs && bun ../scripts/verify-ledger-client.mjs && bun run build)
```

Use only disposable databases for tests. PostgreSQL-specific tests need the dedicated database settings described by [the CI workflow](.github/workflows/test.yml). For installer checks, use [the package verification procedure](desktop/README.md#check-an-installer). The [release evidence](docs/releases/desktop-v0.1.0-6/README.md) separates synthetic checks from owner acceptance.

## Deployment

Choose the [deployment guide](docs/deployment/README.md) for [Vercel services](docs/deployment/vercel.md), [a split backend](docs/deployment/vercel-render.md), [AWS](docs/deployment/aws.md), [GCP](docs/deployment/gcp.md) or [self-hosted Docker](docs/deployment/self-hosted.md). The standalone Ubuntu app needs none of these services.

### Published images (GHCR)

[Server release tags](.github/workflows/release.yml) beginning with `v` publish the backend and frontend images, including `latest`. The [main-branch workflow](.github/workflows/build-and-push.yml) is separate. A desktop tag such as `desktop-v0.1.0-6` identifies the Linux release without publishing server images.

## Development process (ADLC)

Work on a feature branch and submit a PR for `develop`. See the [project rules](CLAUDE.md), [delivery gates](docs/adlc.md), [harness documentation](docs/harness-engineering.md) and [tutorial index](docs/tutorials/README.md).

## Directory layout

- [desktop/](desktop/) contains the native window, vault, bundled client, Debian builder and installer tests.
- [frontend/](frontend/) contains the web client, shared screens and in-app guides.
- [backend/](backend/) contains the API, data models, migrations, MCP server and tests.
- [docs/](docs/) contains current guides, design decisions and dated release evidence.

## License

[MIT](LICENSE). The desktop package includes the applicable third-party notices and the [SQLCipher license](desktop/SQLCipher-LICENSE.txt).
