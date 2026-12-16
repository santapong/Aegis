# Design: Aegis v2 Restructuring — Config-Driven YAML/JSON Views, MCP v2 Setup & OpenAI Provider

**Original implementation** · 8 December 2026 on the local v2 branch.
[PR #54](https://github.com/santapong/Aegis/pull/54) includes this work and
the [subsequent corrections](020-money-view-and-agent-safeguards.md).
Use those corrections for current provider, ledger and write behavior.
The verification receipts below record the original test environment.
**Date**: 2026-12-08 (Asia/Bangkok)

## 1. Goals & Architectural Direction

1. **Clean Core Money Spine**: Keep core personal money management (`Transactions`, `Budgets`, `Savings Goals`, `Debts`, `Plans`, `Calendar`, `Gantt`, `Trips`, `Investments`, `Reports`, `AI`) primary while hiding disabled experimental subsystems (`cashflow` workspaces and `finance_ledger` / `line_finance`) behind `GET /api/capabilities` instead of risking a 15k+ LOC deletion in one pass.
2. **Flexible Config-Driven Visualization (`MoneyViewConfig` v1)**: Replace the hardcoded 7-widget dashboard with server-persisted YAML/JSON view configurations (`money_views` table) so users can customize dashboards via YAML/JSON, built-in presets, OpenAI natural-language generation, or MCP agents.
3. **MCP Agent Setup (`aegis-mcp` v2.0.0)**: Promote `mcp>=1.0,<2` and `pyyaml>=6.0` into core backend dependencies and add 15 setup/view/goal/debt tools (33 total) plus atomic `bulk_setup_workspace` and `aegis-mcp --check`.
4. **First-Class OpenAI API Key Support**: Promote `openai` as the default `AI_PROVIDER`, support per-user `UserPreferences.ai_provider` and per-provider encrypted secrets in `user_secrets`, filter OpenAI's model catalog cleanly, and add OpenAI token pricing and `POST /api/ai/generate-view`.

## 2. Database & Migration (`c20261208001`)

Reversible migration `backend/alembic/versions/c20261208001_money_views_and_openai_provider.py` (`down_revision = "a1022lf00001"`):
- Creates `money_views` (`id`, `user_id` FK `users.id ON DELETE CASCADE`, `slug`, `title`, `description`, `is_default`, `schema_version`, `config_json`, `created_at`, `updated_at`, `UniqueConstraint("user_id", "slug")`).
- Adds nullable `user_preferences.ai_provider` (`String(32)`) using `batch_alter_table` for SQLite + PostgreSQL parity.

## 3. Declarative View Config (`MoneyViewConfig` v1)

Canonical schema in `backend/app/schemas/money_view.py` and `frontend/src/types/money-view.ts`:
- `schema_version: 1`
- `global_filters`: `date_range` (`7d` | `30d` | `90d` | `6m` | `12m` | `ytd` | `{start, end}`), `currency`, `categories`, `exclude_categories`, `tags`, `trip_id`, `transaction_type`
- `category_groups`: custom bucket mappings (for example `Needs`, `Wants`, `Future` for 50/30/20 views)
- `layout`: `{ columns: 12 }`
- `widgets` (up to 24, unique `id`, `span` in `4 | 6 | 8 | 12`):
  - `kpi_card`, `bar_chart`, `line_area_chart`, `donut_chart`, `budget_progress`, `goal_tracker`, `gantt_timeline`, `transactions_table`, `ai_summary`

Endpoints under `/api/views`:
- `GET /api/views` (auto-seeds default `"overview"` view)
- `GET /api/views/presets` & `POST /api/views/presets/{preset_id}` (`overview`, `buckets_50_30_20`, `debt_savings_runway`, `plans_trips_timeline`)
- `POST /api/views/validate` (YAML/JSON/dict dry-run validation returning structured field errors)
- `POST /api/views/import`, `POST /api/views`, `GET /api/views/{slug}`, `PUT /api/views/{slug}`, `DELETE /api/views/{slug}`
- `GET /api/views/{slug}/render` (allowlisted SQLAlchemy aggregation returning truthful `basis`, `period`, `currency`, and `filter_scope` per widget)
- `GET /api/views/{slug}/export?format=yaml|json`

## 4. MCP v2 (`aegis-mcp` v2.0.0)

Registered in `backend/app/mcp/tools/__init__.py` (33 tools, 1:1 tool/handler parity):
- `views.py`: `list_views`, `get_view_config`, `upsert_view_config`, `delete_view`, `preview_view_data`, `apply_view_preset`
- `goals_debts.py`: `list_savings_goals`, `create_savings_goal`, `contribute_savings_goal`, `list_debts`, `create_debt`, `update_debt`
- `setup.py`: `get_preferences`, `update_preferences`, `bulk_setup_workspace` (pre-validates all inputs; supports `dry_run=true`; commits all changes atomically on `dry_run=false` or rolls back completely)
- Diagnostics CLI: `aegis-mcp --check` (or `python -m app.mcp.server --check`) prints JSON status covering DB connectivity, `AEGIS_USER_EMAIL` resolution, tool count, and AI key configuration status without exposing secrets.

## 5. OpenAI Provider & Security

- `backend/app/config.py`: adds `openai_api_key`, `openai_base_url`, `openai_model` (default `gpt-4.1-mini`), and sets default `ai_provider = "openai"`.
- `backend/app/models/user_secret.py`: adds `openai_api_key`, `anthropic_api_key`, `groq_api_key`, `typhoon_api_key` alongside backward-compatible `ai_provider_key`.
- `backend/app/services/ai_engine.py`:
  - `resolve_user_ai_config` resolves per-user provider (`UserPreferences.ai_provider` → env) and encrypted secret (`PROVIDER_SECRET_KEYS[provider]` → `ai_provider_key` → env).
  - `_SECRET_PATTERN` redacts hyphenated OpenAI `sk-proj-*` keys as well as `sk-ant-*`, `gsk_*`, and `sk-*`.
  - `_call_tool` uses `max_completion_tokens=1024` for `openai`.
  - `list_provider_models` filters OpenAI non-chat/non-tool model families (`whisper`, `tts`, `dall-e`, `embedding`, `moderation`, `realtime`, `audio`, `transcribe`, `sora`, `babbage`, `davinci`, `gpt-image`, `chatgpt-image`).
  - `generate_view_config` powers `POST /api/ai/generate-view` to draft validated `MoneyViewConfig` + YAML from natural language.
- `backend/app/services/ai_pricing.py`: adds OpenAI pricing entries (`PRICES_AS_OF = "2026-12"`).

## 6. Verification Receipts (2026-12-08)

Because the source volume was mounted `noexec` (blocking native `.so` / `.node` shared object loads in place), backend checks ran with Python `3.11.18` using `.venv` site-packages staged temporarily in `/tmp`, and frontend checks ran with Node `v24.22.3` in a temporary `/tmp` workspace:
- **Alembic reversibility** (`sqlite:////tmp/aegis-mig-test.db`): `upgrade head` → `c20261208001` → `downgrade -1` → `a1022lf00001` → `upgrade head` → `c20261208001` passed.
- **Targeted pytest suite** (`test_openai_provider`, `test_money_views`, `test_mcp_v2`, `test_ai_model_picker`, `test_ai_usage`, `test_secrets`, `test_preferences`, `test_mcp_tools`, `test_mcp_session`, `test_smoke`): **100 passed**.
- **Full pytest suite**: **295 passed**, 24 skipped (PostgreSQL-specific tests skipped without local Postgres), 1 pre-existing failure (`test_line_onboarding_tools.py::test_setup_qr_survives_twenty_hours_then_link_is_persistent` due to `qrcode` missing from the Oct 2 `.venv`).
- **Live MCP smoke**: `bulk_setup_workspace(dry_run=True)`, `bulk_setup_workspace(dry_run=False)`, `upsert_view_config` (YAML), `preview_view_data` (`THB`, `net_savings = 41500.0`), and `python -m app.mcp.server --check` (`status: ok`, `server_version: 2.0.0`, `count: 33`) passed.
- **Frontend verification**: `tsc --noEmit` (0 errors), `scripts/verify-cash-client-session.mjs` passed, `scripts/verify-ledger-client.mjs` passed, and `next build` compiled cleanly with **94/94 static pages** generated (including `/`, `/views/[slug]`, `/settings`, `/mcp-catalog.json`).

**Limits / Pending outside local pass**:
- PostgreSQL integration tests (`24` skipped), `backend/uv.lock` refresh (`uv lock` should be run in CI/dev before `--locked` exports since `mcp` moved to core deps and `pyyaml` was added), and live external OpenAI API calls (tested with mocks locally) remain to be run against live infra when deploying.
