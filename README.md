# Aegis — AI-Powered Money Management

**Linux desktop** · [Aegis Desktop for Ubuntu 24.04 amd64](desktop/README.md)
runs in a GTK window with an encrypted local vault. See the
[install and recovery instructions](desktop/START-HERE.txt).
The following sections describe the server and web application.

AI-powered financial planning with calendar, Gantt charts, cookie-session auth, Stripe payments, keyboard-first navigation, PDF reports, and smart recommendations powered by Claude, Typhoon, or Groq.

Status: **v1.3.0 — generally available.** See [CHANGELOG.md](CHANGELOG.md) — v1.3.0 is a UX restraint pass (cosmic backdrop confined to marketing routes, collapsible sidebar clusters, a customizable dashboard widget grid, a consolidated 9-step type scale), on top of v1.2.0's security work (httpOnly cookies, Google sign-in, FK cascade, body-size cap), multi-DB compatibility, the cache layer, and a full performance pass. [ROADMAP.md](ROADMAP.md) tracks longer-term direction.

Public landing page: [`/landing`](http://localhost:3000/landing). Sign-in: email/password or **Google** (configurable via `GOOGLE_OAUTH_CLIENT_ID`).

For a deeper look at how the system is put together — layered backend, frontend state model, data model, auth flow, deployment topologies — see [`docs/architecture.md`](docs/architecture.md).

## Architecture at a glance

![Architecture at a glance](docs/diagrams/readme-architecture-at-a-glance.svg)

<sub>Hand-authored SVG: [readme-architecture-at-a-glance.svg](docs/diagrams/readme-architecture-at-a-glance.svg) · [C4 model](https://c4model.com/) · palette and conventions in [THEME.md](docs/diagrams/THEME.md)</sub>

## Tech Stack

| Layer       | Technology                                                              |
|-------------|-------------------------------------------------------------------------|
| Backend     | Python 3.11+, FastAPI (lifespan + pure-ASGI middleware), SQLAlchemy 2.0, Pydantic v2 |
| Database    | SQLite (dev) / Postgres 13–17 / MySQL 8 / MariaDB 10.5+ / managed equivalents — see [`docs/databases.md`](docs/databases.md) for the 20-target compatibility matrix |
| Migrations  | Alembic with batch-mode for SQLite parity                               |
| Cache       | Pluggable (memory / Redis / disabled) — `CACHE_BACKEND` env             |
| Auth        | JWT (HS256) in httpOnly `aegis_session` cookie + bcrypt + Google Identity Services ID-token flow |
| Rate limit  | Redis-backed fixed-window (falls back to in-memory) with per-route strict prefixes |
| AI          | Anthropic Claude / Typhoon / Groq — `AI_PROVIDER` env; model, credential and usage/cost are configurable in-app (Settings → Preferences) |
| Payments    | Stripe test + live, webhooks, redirects from `FRONTEND_URL`             |
| Reports     | WeasyPrint (PDF) + matplotlib (server-side charts)                      |
| Exports     | NDJSON streaming for downstream warehouses — see [`docs/analytics-warehouses.md`](docs/analytics-warehouses.md) |
| Frontend    | Next.js 15, React 19, TypeScript                                        |
| Styling     | Tailwind CSS v4, shadcn/ui, 3 cosmic themes                             |
| Charts      | Recharts (dynamic-imported on dashboard for −43% First Load JS)         |
| State       | Zustand (no JWT in localStorage) + TanStack React Query v5              |
| UX          | `driver.js` onboarding + `react-hotkeys-hook` shortcuts                 |
| Hardening   | `GZipMiddleware`, request-body-size cap, FK `ON DELETE CASCADE`, statement timeouts |
| CI/CD       | GitHub Actions: pytest matrix (SQLite × Postgres × py3.11/12) + Trivy SARIF + GHCR multi-arch (`amd64` + `arm64`) |

## Quick Start

### Deploy to Vercel (default)

The root [`vercel.json`](vercel.json) is already wired for Vercel's `experimentalServices` mode — both the Next.js frontend AND the FastAPI backend run on Vercel, with Neon for Postgres.

```bash
npm i -g vercel && vercel login
vercel link                              # links the repo to a Vercel project

# Provision a Neon Postgres at https://neon.tech, then set the env vars:
vercel env add DATABASE_URL production   # paste the Neon pooler URL
vercel env add JWT_SECRET_KEY production # paste output of: openssl rand -hex 32

vercel deploy --prod                     # build + deploy to production
```

Then run `alembic upgrade head` once against the Neon URL to migrate the schema (Vercel's serverless runtime can't run the migration on boot).

Full step-by-step runbook: [`docs/deployment/vercel.md`](docs/deployment/vercel.md). Trade-offs vs Docker are documented — PDF export, the background worker, and AI calls > 10 s are disabled on Vercel Hobby (the latter works on Pro).

### Run locally with Docker

```bash
cp .env.example .env
# Edit .env and replace JWT_SECRET_KEY=CHANGE-ME-IN-PRODUCTION with a real secret:
openssl rand -hex 32

docker compose up -d            # production-ish
# or, for hot reload:
make dev
```

Or use `make setup`, which does both steps for you and generates a fresh JWT secret idempotently.

Frontend: http://localhost:3000 • Backend: http://localhost:8000

The default `DATABASE_URL` is SQLite so you can run end-to-end with zero infra.

### Or run natively via `make`

```bash
make migrate      # alembic upgrade head
make seed         # populate with demo@aegis.local + 120 days of data
make backend      # uvicorn --reload
make frontend     # bun run dev
make test         # backend pytest
```

> **Native runs read `backend/.env`, not the repo-root `.env`.** Pydantic resolves `env_file` relative to the working directory and both `make migrate` and `make backend` `cd backend` first, while docker compose reads the root file. Symlink them so there is one source of truth: `ln -s ../.env backend/.env` (both paths are already covered by the `.env*` gitignore rule).

### Enable the AI features

`/api/ai/*` is disabled until a provider credential is present. **Groq has a free tier and is the cheapest way to start** — every AI call is a single forced tool call with a small aggregate payload, so it does not need a frontier model:

```bash
# in .env
AI_PROVIDER=groq
GROQ_API_KEY=gsk_...        # https://console.groq.com
```

Anthropic (`AI_PROVIDER=anthropic` + `ANTHROPIC_API_KEY`) and Typhoon (`AI_PROVIDER=typhoon` + `TYPHOON_API_KEY`) work the same way.

Once running, **Settings → Preferences** lets you change the model, store the API key encrypted server-side, and see metered token usage with a cost estimate — no redeploy needed. The model list is fetched from the provider and filtered to models that can actually do a tool call, so a retired model can't be selected. See [`docs/design/006`](docs/design/006-ai-provider-configuration.md).

WeasyPrint (for PDF export) needs Cairo / Pango. On Debian / Ubuntu: `sudo apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 libffi-dev`. On macOS: `brew install pango cairo gdk-pixbuf libffi`. The GHCR image bakes these in.

### Published images (GHCR)

After `git tag v1.0.0 && git push --tags`, the `release.yml` workflow publishes:

```
ghcr.io/santapong/aegis-backend:1.0.0
ghcr.io/santapong/aegis-frontend:1.0.0
```

## First-time user flow

![First-time user flow](docs/diagrams/readme-first-time-user-flow.svg)

<sub>Diagram source: [readme-first-time-user-flow.mmd](docs/diagrams/src/readme-first-time-user-flow.mmd)</sub>

1. Open http://localhost:3000/welcome for the landing page, or jump straight to `/register`.
2. Register with email + username + password (≥8 chars).
3. Log in — the JWT is stored in the Zustand auth store.
4. The **onboarding tour** walks you through Dashboard → Transactions → Budgets → AI Advisor on first login. Skip it or replay it from **Settings → Preferences → Restart tour**.
5. Press <kbd>?</kbd> anytime for the shortcut cheatsheet; <kbd>/</kbd> opens the global command palette.

Or, to explore with pre-loaded data:

```bash
make seed
# then log in with: demo@aegis.local / demo-password-123
```

## Features

![Features](docs/diagrams/readme-features.svg)

<sub>Diagram source: [readme-features.mmd](docs/diagrams/src/readme-features.mmd)</sub>

- **Landing** — public `/welcome` marketing page (chrome-less, CTA to register).
- **Dashboard** — KPI cards, spending charts, financial health score, cash-flow forecast, AI-generated insights.
- **Transactions** — CRUD, CSV import with preview, recurring / subscription tracker, multi-tag categorization, free-text search (`?q=`).
- **Budgets** — period-based limits with budget-vs-actual comparison.
- **Savings Goals** — target tracking with contributions.
- **Debt Tracker** — avalanche / snowball payoff strategies with interest calculations.
- **Plans & Goals** — hierarchical financial plans with progress tracking.
- **Calendar Planner** — monthly / weekly views, drag-drop rescheduling.
- **Gantt Chart** — timeline visualization with zoom levels, mobile touch scrolling.
- **Reports** — category comparison, trend analysis, CSV **and PDF** export (WeasyPrint).
- **Payments** — Stripe test-mode checkout with webhook-driven status updates. The API remains active; the frontend page is hidden from navigation since v1.3.0 (route `/payments` kept for easy restore).
- **AI Advisor** — spending analysis, budget recommendations, 6-month forecasting, weekly summary.
- **Notifications** — server-backed budget / bill / goal / anomaly alerts with idempotent dedupe keys.
- **Onboarding tour** — first-run walkthrough (`driver.js`), replayable from Settings.
- **Keyboard shortcuts** — `N` new, `/` search, `?` cheatsheet, `g d/t/b/c/r` navigation.
- **Docs** — in-app `/docs` page with API reference and user guide.

## Keyboard shortcuts

| Key | Action |
|-----|--------|
| `N` | New transaction |
| `/` | Open command palette / focus search |
| `?` | Show cheatsheet |
| `g d` | Go to dashboard |
| `g t` | Go to transactions |
| `g b` | Go to budgets |
| `g c` | Go to calendar |
| `g r` | Go to reports |
| `Esc` | Close dialog / palette |

## API Docs

When `DEBUG=true`:

- Swagger UI: http://localhost:8000/api/docs
- ReDoc:      http://localhost:8000/api/redoc

In production (`DEBUG=false`) these are disabled.

## MCP server (`aegis-mcp`)

Aegis ships a stdio MCP server that exposes the 18 most-useful tools
(transactions, budgets, plans, trips, dashboard, AI advisor) to any MCP
client — Claude Desktop, Claude Code, or Cursor. It runs in-process and
queries the same database as the FastAPI backend.

Local-trust model: the server resolves the user via `AEGIS_USER_EMAIL`
instead of a short-lived JWT, since the binary spawns as a child process of
your MCP client and already shares the same machine.

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "aegis": {
      "command": "uv",
      "args": ["run", "--project", "/abs/path/to/Aegis/backend", "aegis-mcp"],
      "env": {
        "AEGIS_USER_EMAIL": "you@example.com",
        "DATABASE_URL": "sqlite:////abs/path/to/Aegis/money_management.db",
        "JWT_SECRET_KEY": "match-the-backend"
      }
    }
  }
}
```

### Claude Code

```bash
claude mcp add aegis -- uv run --project ./backend aegis-mcp
```

Then in a session try: "list my trips", "show this month's budget vs actual",
"create a trip called Bangkok May 2026 from May 20 to May 27".

## Testing

```bash
make test
# or:
cd backend && uv pip install -e '.[test]' && pytest
```

Smoke tests live in `backend/tests/test_smoke.py` and cover `/api/health` plus the register → login → authorized-request flow.

## Development process (ADLC)

Aegis is built with an **Agentic Development Life Cycle** — a plan → build → ship loop where each phase is driven by a Claude Code harness primitive (a skill, a subagent, or a workflow). Whether you're a human or an agent, start here:

- **[`CLAUDE.md`](CLAUDE.md)** — the always-loaded harness index: branch rules, commands, guardrails, and which skill to reach for.
- **[`docs/adlc.md`](docs/adlc.md)** — the lifecycle: the eight phases, their gates, and a worked example.
- **[`docs/harness-engineering.md`](docs/harness-engineering.md)** — how the `.claude/` harness is built and extended (skills, subagents, workflows, hooks, MCP).
- **Skills** in [`.claude/skills/`](.claude/skills/) — `project-manager`, `multi-agent-orchestration`, `workflow`, `frontend-design-team`, `aegis-troubleshooting`.

## Deployment

Aegis is designed Vercel-first: the root [`vercel.json`](vercel.json) configures Vercel's `experimentalServices` mode so a single `vercel deploy` ships both the Next.js frontend and the FastAPI backend. Five recipes are documented in [`docs/deployment/`](docs/deployment/):

| Recipe | Frontend | Backend | DB | ~Monthly cost |
|--------|----------|---------|-----|---------------|
| [**Vercel (all-in)**](docs/deployment/vercel.md) **(default)** | Vercel | Vercel serverless Python | Neon | **$0** Hobby |
| [Vercel + Render](docs/deployment/vercel-render.md) | Vercel | Render / Fly / Railway | Neon | $7 |
| [AWS](docs/deployment/aws.md) | Vercel / Amplify / container | App Runner / ECS Fargate | RDS Postgres | $25–60 |
| [GCP](docs/deployment/gcp.md) | Vercel / Firebase / Cloud Run | Cloud Run | Cloud SQL | $0–25 |
| [Self-hosted](docs/deployment/self-hosted.md) | Same VPS | Same VPS | Same VPS | $5–20 |

Each recipe is a step-by-step runbook with env-var lists, smoke tests, and rollback notes. Start with the [overview](docs/deployment/README.md) if you're unsure which to pick. The Vercel + Render recipe includes a **UAT acceptance checklist** covering auth, data isolation, cookie attrs, rate-limit, body-size cap, FK cascade, exports, and observability — runnable before inviting external testers.

For tutorials covering the user-facing flows + operator concerns, see [`docs/tutorials/`](docs/tutorials/) (getting started, CSV import, AI assistant, deploy-production, caching). For performance work still on the backlog, see [`docs/PERFORMANCE_BACKLOG.md`](docs/PERFORMANCE_BACKLOG.md).

The repo includes:

- A [`build-and-push.yml`](.github/workflows/build-and-push.yml) workflow that pushes both images to GHCR on every `main` push (plus optionally ECR and Artifact Registry when the right secrets are set).
- Make targets — `make image-backend`, `make image-frontend`, `make push-ghcr OWNER=…`, `make push-ecr REGION=… ACCOUNT=…`, `make push-gar REGION=… PROJECT=… REPO=…`, `make deploy-vercel`.
- Per-service `.env.example` files: [`frontend/.env.example`](frontend/.env.example), [`backend/.env.example`](backend/.env.example).
- A [`frontend/vercel.json`](frontend/vercel.json) that pins the framework and root directory for Vercel imports.

## Directory layout

![Directory layout](docs/diagrams/readme-directory-layout.svg)

<sub>Diagram source: [readme-directory-layout.mmd](docs/diagrams/src/readme-directory-layout.mmd)</sub>

## License

MIT — see [LICENSE](LICENSE).
