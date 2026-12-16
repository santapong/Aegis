# Aegis roadmap

**16 December 2026.** The Ubuntu desktop and the web service have separate
release lines. See [release history](CHANGELOG.md) and [desktop verification](docs/releases/desktop-v0.1.0-6/README.md).

## Current work

| Area | Delivered | Next evidence |
| --- | --- | --- |
| Ubuntu Desktop 0.1.0-6 | An offline single-owner vault, packaged screens, CSV/PDF exports, recovery and a tested update from 0.1.0-4 | Confirm a clean installation on another Ubuntu account and owner acceptance with a separately retained backup. |
| Shared financial views | Posted effects, refund handling, date windows and overlap-safe combined budget totals | Keep view, report and agent totals aligned under new filters and currencies. |
| Web development | Configurable views, eight provider configurations, owner-bound approvals and MCP v2 | Test live providers only with permission. Review schema changes and backups before any production release. |

These checks and open questions do not schedule deployment. Desktop does not
synchronize a hosted ledger.

## Cash-planning extension — October 2, 2026

M0–M3 is implemented and locally verified for a single-owner personal/business pilot, including reviewed CSV intake, recurring payments, reservations/installments, in-app alerts, receivables/bills, partial settlements, thirteen-week cash and immutable saved forecasts. Production rollout, independent review and comprehension feedback remain open. M4.1–M4.2 workspace LINE capture is implemented and locally verified; its real channel pilot and next-connector decision remain open. See the [M3 guide](docs/releases/2026-10-02-m3-business-cash-review.md), [full workflow](docs/plans/2026-10-02-all-m-workflow.md), [implementation plan](docs/plans/2026-10-02-cashflow-implementation.md) and [first-release guide](docs/releases/2026-10-02-first-cashflow-release.md). This extension does not replace the historical v1.4.9 release status above.

## Release map

![Release map](docs/diagrams/roadmap-release-map.svg)

<sub>Diagram source: [roadmap-release-map.mmd](docs/diagrams/src/roadmap-release-map.mmd)</sub>

| Release | Theme | Status |
|---------|-------|--------|
| v0.1 – v0.6 | Scaffold → auth → multi-db → AI tool_use | ✅ Shipped |
| v0.7.0 | shadcn/ui tokens + smoke tests | ✅ Shipped |
| v0.8.0 | First-run & discoverability | ✅ Shipped |
| v0.9.0 | Scale & export | ✅ Shipped |
| **v1.0.0** | **General availability** | ✅ **Shipped** |
| v1.1.0 | MCP server + Trip entity + budget overrun alerts | ✅ Shipped |
| v1.2.0 | Perf audits + deploy story + market data + budget templates | ✅ Shipped |
| v1.3.0 | UX restraint pass + customizable dashboard widgets | ✅ Shipped |
| v1.4.0–v1.4.9 | Runtime AI configuration + public-site and visual-system refinements | ✅ Shipped |
| v1.5.0 | Union identity and guarded web delivery | Released 25 October 2026 |
| desktop-v0.1.0-6 | Offline Ubuntu 24.04 amd64 app | Desktop release, 16 December 2026 |

---

## Personal and business cash planning — planned October 2, 2026

The [implementation plan](docs/plans/2026-10-02-cashflow-implementation.md) turns the October 1 workspace proposal into five gated milestones: trusted cash inputs, dated planning, everyday review, business operations, then LINE capture. M0–M1 are the proposed first usable release. That initial planning checkpoint is historical. The current local status is recorded above and in the [completion audit](docs/validation/2026-10-02-all-m/completion-audit.md); the public application feature release remains open. This addition does not change the historical release table above.

## Post-v1.2 direction

Captured here for continuity; not scoped.

![Post-v1.2 direction](docs/diagrams/roadmap-post-v1-0-direction.svg)

<sub>Diagram source: [roadmap-post-v1-0-direction.mmd](docs/diagrams/src/roadmap-post-v1-0-direction.mmd)</sub>

### Smart AI & real-time
- Implemented on the web development branch. Provider and model selection, measured token usage and cost estimates are covered by the [AI guide](docs/tutorials/03-using-the-ai-assistant.md).
- WebSocket streaming for the AI agent (replace current request/response).
- The web agent can query spending by category and date. An open check is how consistently different models interpret the same question.
- AI auto-categorization of imported CSV rows.
- Tax optimization suggestions based on transaction categories.
- Live dashboard updates when transactions are added from another session.

### Feature expansion
- ~~Investment portfolio (stocks / ETF / crypto) with price feeds.~~ ✅ Shipped: v1.1.0 portfolio + v1.2.0 market data (Finnhub/Binance) + watchlist.
- ~~Budget templates (50/30/20, zero-based) that users can adopt with one click.~~ ✅ Shipped in v1.2.0.
- Multi-currency with daily FX conversion.
- Receipt / attachment upload per transaction (image storage).
- Shared budgets between users (household mode).

### Integrations & data
- Plaid / bank-API auto-import.
- Receipt OCR from uploaded images.
- Email / push notifications (SMTP + Web Push).
- **Outbound webhooks** — generic delivery channel for budget/anomaly/bill events (follow-up to v1.1 MCP work).
- **LINE Messaging API** — push notifications and a chat-driven expense logger. The user-settings token storage this needed now exists: the `user_secrets` table added for the AI provider key is deliberately general, so the LINE token is a new key name rather than a new table (see [`docs/design/006`](docs/design/006-ai-provider-configuration.md), Decision 4). Still needs the background task system.
- **AI auto-categorization with review queue** — the "correct useful data" loop on top of the CSV importer.
- Additional CSV connectors for common Thai / UK / EU banks.
- Postgres `tsvector` + GIN index upgrade for transaction search (replaces the v0.8 `ILIKE` MVP).

### Ops & SRE
- Horizontal scale via async workers (RQ or Celery) for heavy AI / PDF jobs.
- Prometheus `/metrics` endpoint.
- Structured error tracking (Sentry).
- Automated load testing against a seeded demo DB.

### Experience & visual platform

- ✅ WebGL2 comet implementation delivered through Phase 5: renderer and core,
  procedural tail, GPU particles, restrained transparent bloom, and
  fine-pointer parallax. See
  [`docs/design/007`](docs/design/007-webgl-comet-hero.md).
- ✅ **Phase 6 — reference depth and stabilization:** concept-art depth,
  automatic context-loss recovery, deterministic desktop/mobile/reduced-motion
  capture states, and development frame-pacing diagnostics are implemented.
  Engineering verification is recorded in
  [`docs/validation/comet-phase-6`](docs/validation/comet-phase-6.md).
- ✅ **Phase 7 — cinematic arrival and settled composition:** the comet enters
  once from the upper-left, follows a downward-right Bézier arc, and settles
  near the desktop right-center with its long connected tail held toward the
  upper-left. Only restrained plasma, glow, particles, breathing, and pointer
  response continue after arrival; reduced motion opens directly on the final
  composition.
- ✅ **Phase 8 — scroll direction and reference silhouette:** landing-page
  scroll progress now scrubs the connected comet pose through a sticky hero
  scene while shader flow remains ambient. The settled artwork uses a compact
  star-like head, layered orbital rings, a viewport-spanning S-curve, finer
  energy filaments, and denser depth-tiered dust to match the supplied concept's
  proportions without adding a raster runtime dependency.
- ⏳ **Release sign-off:** capture the deterministic baselines and record a
  physical mobile-device trace when browser/device access is available. This is
  an evidence gate, not additional implementation scope; adaptive quality stays
  deferred unless those measurements show a sustained problem.

---

## Web architecture snapshot

![Architecture snapshot (current)](docs/diagrams/roadmap-architecture-snapshot-current.svg)

<sub>Hand-authored SVG: [roadmap-architecture-snapshot-current.svg](docs/diagrams/roadmap-architecture-snapshot-current.svg) · conventions in [THEME.md](docs/diagrams/THEME.md)</sub>

## Web stack

| Layer      | Technology                                                      |
|------------|-----------------------------------------------------------------|
| Backend    | Python 3.11+, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic      |
| Database   | SQLite / PostgreSQL 16 / MySQL                                   |
| Auth       | JWT (HS256) + bcrypt                                             |
| AI | Optional provider adapters, agent tools and owner confirmations |
| Payments   | Stripe test mode                                                 |
| Reports    | WeasyPrint (PDF) + matplotlib + Jinja2                           |
| Frontend   | Next.js 15, React 19, TypeScript, Bun                            |
| Styling    | Tailwind CSS v4, shadcn/ui (Radix primitives)                    |
| State      | Zustand + TanStack React Query v5                                |
| Perf       | `@tanstack/react-virtual`                                        |
| UX         | `driver.js` + `react-hotkeys-hook`                               |
| Charts     | Recharts                                                         |
| DevOps     | Docker Compose, GitHub Actions (GHCR multi-arch release)         |
