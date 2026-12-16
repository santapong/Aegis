# Architecture

A map of how Aegis is put together. Read this before the design docs in [`design/`](design/) — those cover specific decisions in depth; this covers the system.

For deployment topology specifically, see [`deployment/`](deployment/). For the data model in storage terms, see [`databases.md`](databases.md).

Structural diagrams here follow the [C4 model](https://c4model.com/) — colour carries the role of each element (container, datastore, external system). The palette and the drawing conventions are in [`diagrams/THEME.md`](diagrams/THEME.md).

## Desktop and web boundaries

[Desktop 0.1.0-6](../desktop/README.md) bundles a React client and selected
FastAPI routers in one Ubuntu application. GTK 4 owns the window and file
chooser. WebKitGTK loads static assets from `aegis://app`. A dispatcher
handles requests in process without a listening port. The desktop owner
adapter binds the unlocked profile to a single SQLCipher worker. Each
vault belongs to one Linux account and uses one ledger currency.

A lock discards the active view and closes the unlocked connection. A
backup contains encrypted local records. A restore validates the proposed
file and preserves an earlier vault before replacement. This does not
authenticate a web account or connect to a server. See the
[desktop design](design/019-linux-desktop.md) and
[recovery procedure](../desktop/README.md#back-up-restore-or-remove).

The remaining service diagrams describe the web edition.

## System overview

Two services (frontend, backend), one database, and an optional Redis. Everything else (Stripe, the LLM provider, Neon) is an external dependency the backend talks to.

![System overview](diagrams/architecture-system-overview.svg)

<sub>Hand-authored SVG: [architecture-system-overview.svg](diagrams/architecture-system-overview.svg) · conventions in [THEME.md](diagrams/THEME.md)</sub>

The web client normally requests relative `/api/*` paths. On a combined
Vercel deployment, [root service rules](../vercel.json) select the backend.
Local development and split hosting use [Next.js rewrites](../frontend/next.config.ts)
unless an explicit API origin is configured.

## Backend

FastAPI, layered conventionally: middleware → router → service → ORM → DB.

![Backend](diagrams/architecture-backend.svg)

<sub>Hand-authored SVG: [architecture-backend.svg](diagrams/architecture-backend.svg) · conventions in [THEME.md](diagrams/THEME.md)</sub>

### Layout

```
backend/app/
├── main.py           lifespan + middleware stack + router registry
├── config.py         pydantic-settings, validates JWT_SECRET_KEY length etc.
├── database.py       sync + async engine factories + get_db dependency
├── auth.py           bcrypt + jose JWT + cookie helpers
├── cache.py          pluggable backend (memory / redis / disabled)
├── jobs.py           arq enqueue helpers
├── worker.py         arq worker entry point
├── middleware/       request-id · rate-limit · body-size · security
├── models/           SQLAlchemy ORM classes (one per entity)
├── schemas/          Pydantic request / response models
├── routers/          one router per resource (transactions, budgets, …)
├── services/         business logic that's reusable across routers
├── seeds/            demo data fixture
└── mcp/              stdio MCP server (Claude Desktop / Code integration)
```

### Why this shape

- **Routers are thin.** Their job is HTTP — request validation, dependency resolution, status codes. Anything reusable lives in `services/`.
- **Services don't know about HTTP.** `notification_service.evaluate_budget_thresholds(db, user_id)` works the same from a router, a worker job, or a test fixture.
- **One model file per entity** keeps imports cheap and circular-dependency risk low.
- **Two engines coexist.** `get_db` returns a sync `Session` (default for every router today). `get_async_db` returns an `AsyncSession` for routes that need it ([`export.py`](../backend/app/routers/export.py) is the worked example). See [`design/002`](design/002-async-sqlalchemy-migration.md) for when to migrate a route.

### Configuration

[`config.py`](../backend/app/config.py) is a `pydantic-settings` `BaseSettings` that reads from env. It **refuses to boot** in production (`DEBUG=false`) if `JWT_SECRET_KEY` is the placeholder or shorter than 32 chars. The full env catalog with defaults lives in [`backend/.env.example`](../backend/.env.example).

## Frontend

Next.js 15 App Router with a strict server / client split.

![Frontend](diagrams/architecture-frontend.svg)

<sub>Hand-authored SVG: [architecture-frontend.svg](diagrams/architecture-frontend.svg) · conventions in [THEME.md](diagrams/THEME.md)</sub>

### State model

- **Server state**: TanStack React Query v5 — `useQuery` for reads, `useMutation` for writes. `staleTime: 60_000` aligns with the backend's 60 s cache TTL so refetch-on-window-focus doesn't slam the API.
- **Client state**: Zustand stores. `auth-store` holds the logged-in user (no JWT in localStorage — auth is cookie-based). `app-store` holds theme + UI preferences. `notification-store` mirrors the bell-icon feed.
- **No JWT in localStorage.** Auth is httpOnly `aegis_session` cookie. The frontend never touches the token directly.

### Routing strategy

The dashboard loads a saved view and renders the owner's current records.
Most workspace screens fetch their data with React Query. The
[server component proposal](design/003-rsc-dashboard-migration.md)
describes an earlier alternative.

### Landing-page WebGL

The public landing hero mounts an isolated, dependency-free WebGL2 subsystem.
React owns only the canvas lifecycle and user-input policy; the renderer owns
GPU resources, timing, scene updates, responsive quality, and cleanup. The
scene is split into the comet core, procedural tail, seeded GPU particle layer,
and a reduced-resolution transparent bloom pass. Unsupported contexts keep the
ordinary CSS page background, so the visual effect is never required for
navigation or content. See
[`design/007-webgl-comet-hero.md`](design/007-webgl-comet-hero.md).

## Money views and reporting

A saved view stores the owner, identifier, layout and filters. The server
validates its YAML or JSON against [the view schema](../backend/app/schemas/money_view.py).
The [activity reader](../backend/app/services/money_activity.py) selects
personal transactions until an owner opens the tracked ledger. It then
uses signed effects checked against journal postings, plus eligible
confirmed legacy history. The read omits separate cash workspaces and
migrated duplicates. No chart performs foreign exchange.

Refunds reduce spending. One transaction may affect several budgets, but
contributes once to the combined figure. The same checks inform web agent
queries. A missing or inconsistent projection blocks the read.
See [examples and failure cases](design/020-money-view-and-agent-safeguards.md).

## Data model

The interesting relationships, not every column. Full schema is in [`backend/app/models/`](../backend/app/models/) and migrations are in [`backend/alembic/versions/`](../backend/alembic/versions/).

![Data model](diagrams/architecture-data-model.svg)

<sub>Diagram source: [architecture-data-model.mmd](diagrams/src/architecture-data-model.mmd)</sub>

Two design choices worth flagging:

1. **`category` is a string**, not a foreign key to a `Category` table. Users invent categories ad-hoc on transaction create. Rename = update string. Lower flexibility, much less ceremony.
2. **`tags` are first-class entities** scoped per user — a many-to-many lets one transaction belong to multiple cohorts ("`groceries` + `family-visit`") without overloading category.

Every FK uses `ON DELETE CASCADE` (added in v0.9.6 migration). Deleting a `User` cleans up every owned row in one transaction, no orphans.

## Authentication

Email + password with optional Google ID-token. Session is an httpOnly cookie carrying a 24-hour JWT.

![Authentication](diagrams/architecture-authentication.svg)

<sub>Diagram source: [architecture-authentication.mmd](diagrams/src/architecture-authentication.mmd)</sub>

**Auto-link**: if a Google account's `email` matches an existing email/password user, the next Google sign-in attaches `google_subject` to that user. The original password keeps working — both paths are valid.

## Caching

Pluggable backend chosen via `CACHE_BACKEND`. Pattern: read-through with explicit invalidation on writes. Details in [`tutorials/11-caching.md`](tutorials/11-caching.md).

![Caching](diagrams/architecture-caching.svg)

<sub>Diagram source: [architecture-caching.mmd](diagrams/src/architecture-caching.mmd)</sub>

Cached today: `/api/dashboard/{summary,charts,health-score,cashflow-forecast,bundle}` + `/api/ai/{weekly-summary,insights}`. 60 s TTL. Every transaction mutation calls `invalidate_user_all(user_id)` which drops every dashboard scope for that user.

## Rate limiting

Fixed-window-per-IP middleware. Redis-backed when `CACHE_BACKEND=redis`, falls back to per-process in-memory otherwise (loses cross-worker accuracy but doesn't fail open). Strict-prefix list (`/api/auth/{login,register,google,logout}`, `/api/export/`) gets its own tighter limits to slow brute-force.

## Background jobs

Long-running work (PDF generation, AI batch summaries) is queued onto `arq` + Redis. The worker is a separate process. Job lifecycle:

![Background jobs](diagrams/architecture-background-jobs.svg)

<sub>Diagram source: [architecture-background-jobs.mmd](diagrams/src/architecture-background-jobs.mmd)</sub>

Backward-compat: when `CACHE_REDIS_URL` isn't set, `?background=true` falls back to inline rendering on the request thread. That keeps a single-pod dev / Vercel-Hobby deploy functional (within timeout limits). Design in [`design/001`](design/001-background-worker-queue.md).

## AI integration

The web app uses the server for provider calls. Supported configurations
include OpenAI, Anthropic, Gemini, OpenRouter, Groq, Typhoon, Ollama and
Custom. A chat may involve multiple model calls and tool results.
The desktop runtime excludes the AI router and provider clients.

### Runtime configuration

| Surface | Responsibility |
| --- | --- |
| `GET /api/ai/models` | Resolve the active provider and its approved destination before listing usable models. |
| `GET /api/ai/usage` | Return measured tokens and an estimated cost. Flag models without a price. |
| `POST /api/ai/chat` | Send the conversation and relevant owner-scoped tool results to the chosen provider. Return proposed actions for review. |
| `POST /api/ai/agent/apply` | Check the signed fields, owner and expiry. Commit the resource and retry receipt in one transaction. |
| `POST /api/ai/generate-view` and `POST /api/views/preview` | Produce a draft configuration and check its presentation before saving. |

Only the configured provider destination can receive a saved or server key.
Operator-approved alternatives for Ollama and Custom receive no such key.
Financial context can still leave the deployment. See
[provider safeguards](design/020-money-view-and-agent-safeguards.md)
and the [user guide](tutorials/03-using-the-ai-assistant.md).

The [MCP server](../README.md#mcp-server-aegis-mcp) runs separately over
stdio. It trusts a locally selected active user. A direct tool write has a
different authorization path from an interactive agent confirmation.

## Deployment topology

Aegis supports five recipes (see [`deployment/`](deployment/)) but they collapse into two shapes:

![Deployment topology](diagrams/architecture-deployment-topology.svg)

<sub>Diagram source: [architecture-deployment-topology.mmd](diagrams/src/architecture-deployment-topology.mmd)</sub>

Choose a container backend when the workload needs native PDF dependencies
or background jobs. See [the deployment comparison](deployment/README.md).

## Observability

- **Logs**: `loguru` everywhere. `LOG_FORMAT=json` in prod for CloudWatch / Cloud Logging / Logtail. `/api/health` probe traffic is suppressed from access logs (otherwise it dominates).
- **Health check**: `GET /api/health` runs `SELECT 1` against the DB. A 200 means the app can actually serve traffic, not just that the process is alive.
- **Request ID**: `RequestIDMiddleware` adds `X-Request-ID` to every response. Pair it with `loguru`'s bound context to correlate logs across the request lifecycle.
- **Tracking**: Sentry isn't wired in yet. Until then, alert on `level=ERROR` log lines.

## Cross-cutting design choices

A few decisions worth understanding before contributing:

1. **JWT in httpOnly cookie, not localStorage.** Eliminates an entire class of XSS-driven token theft. Cost: CSRF surface needs handling (we use SameSite=Lax + same-origin via Vercel rewrites).
2. **One Pydantic model per response shape, not generic dicts.** Every cached scope's JSON has a schema — when the schema changes, the deploy can flush cache and rebuild. See `tutorials/11-caching.md` ` "Cached values broke after a deploy".
3. Shared services run behind several entry points. Check their dependencies
   against the desktop allowlist before introducing a new import.
4. **No ORM relationship lazy-loading in async paths.** Async routes must `selectinload()` upfront — touching an unloaded relationship inside async raises `MissingGreenlet`. Sync routes can be lazy. See [`design/002`](design/002-async-sqlalchemy-migration.md).
5. **Cache is an optimization, never a correctness layer.** Every cached read has a TTL ≤ 60 s and an invalidation hook on related writes. If Redis vanishes, the app degrades to "every read hits the DB" — no 500s.

## Where to look next

| Question | File |
|----------|------|
| How do I install the Ubuntu edition? | [Desktop installation](../desktop/README.md) |
| How do I deploy this? | [`deployment/README.md`](deployment/README.md) |
| Which database should I use? | [`databases.md`](databases.md) |
| How does the cache work? | [`tutorials/11-caching.md`](tutorials/11-caching.md) |
| Why is the worker queue shaped this way? | [`design/001-background-worker-queue.md`](design/001-background-worker-queue.md) |
| When should I convert a route to async SQLAlchemy? | [`design/002-async-sqlalchemy-migration.md`](design/002-async-sqlalchemy-migration.md) |
| Is RSC worth migrating the dashboard to? | [`design/003-rsc-dashboard-migration.md`](design/003-rsc-dashboard-migration.md) |
| How is the landing-page WebGL comet built? | [`design/007-webgl-comet-hero.md`](design/007-webgl-comet-hero.md) |
| What performance work is still on the backlog? | [`PERFORMANCE_BACKLOG.md`](PERFORMANCE_BACKLOG.md) |
| How do I run analytics on top of this data? | [`analytics-warehouses.md`](analytics-warehouses.md) |
