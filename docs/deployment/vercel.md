# Deploy: Vercel (recommended)

This is a web deployment. [Aegis Desktop](../../desktop/README.md) runs
offline and needs no Vercel configuration. The root [service map](../../vercel.json)
routes Next.js and FastAPI in one project, with an external PostgreSQL
database. Review [the workflow](vercel-deploy-workflow.md) before deploying.

![Deploy: Vercel (recommended)](../diagrams/deployment-vercel-deploy-vercel-recommended.svg)

<sub>Diagram source: [deployment-vercel-deploy-vercel-recommended.mmd](../diagrams/src/deployment-vercel-deploy-vercel-recommended.mmd)</sub>


> For native PDF support or a persistent worker, review the [split-backend option](vercel-render.md).

## Hard limitations of this path

The serverless backend has different runtime constraints from the desktop and container builds.

![Hard limitations of this path](../diagrams/deployment-vercel-hard-limitations-of-this-path.svg)

<sub>Diagram source: [deployment-vercel-hard-limitations-of-this-path.mmd](../diagrams/src/deployment-vercel-hard-limitations-of-this-path.mmd)</sub>

| Feature | Why it breaks | What happens |
|---|---|---|
| **PDF export** (`/api/reports/export.pdf`) | WeasyPrint needs Cairo + Pango + GDK-Pixbuf shared libs not in Vercel's runtime | Endpoint returns 503 cleanly with a JSON error |
| **Background worker queue** (`/api/jobs/*` + arq) | Vercel has no long-lived processes | Endpoints still mounted; calling `?background=true` falls back to inline rendering |
| **Long model requests** | A provider call can exceed the deployment time limit. | Check the configured duration and use an appropriate backend for the workload. |

Check every enabled feature in the intended environment. A successful preview does not verify an existing database, payment gateway or model connection.

For an alternative with a container backend, see [Vercel and Render](vercel-render.md).

## Step 1 — Provision Postgres (Neon)

Same as [vercel-render.md Step 1](./vercel-render.md#step-1--provision-postgres-neon). Copy the connection string from Neon — **use the `-pooler.neon.tech` URL**, not the direct one. Vercel's serverless Python opens a new connection per function invocation; the pooler endpoint is what makes that scale.

## Step 2 — Set up the Vercel project

1. `vercel.com` → **Add New → Project** → import your fork
2. Vercel detects the `vercel.json` at repo root and shows the two services (frontend + backend) — that's the screen you're looking at right now
3. **Confirm** the service config:
   - `frontend` → route `/`
   - `backend` → route `/api`
4. **Environment Variables** — set these once at the project level; both services see them. Required minimum:

   ```
   DATABASE_URL=postgresql://user:pass@ep-xxx-pooler.region.aws.neon.tech/neondb?sslmode=require
   JWT_SECRET_KEY=<openssl rand -hex 32>
   FRONTEND_URL=https://<your-app>.vercel.app
   CORS_ORIGINS=["https://<your-app>.vercel.app"]
   LOG_FORMAT=json
   DEBUG=false
   CACHE_BACKEND=memory
   AUTH_COOKIE_SAMESITE=lax
   ```

   Optional add-ons (set if you want them):

   ```
   AI_PROVIDER=anthropic                  # Optional example
   ANTHROPIC_API_KEY=...                   # Configure only for that provider
   STRIPE_SECRET_KEY=sk_test_...           # Stripe checkout
   STRIPE_PUBLISHABLE_KEY=pk_test_...
   STRIPE_WEBHOOK_SECRET=whsec_...
   GOOGLE_OAUTH_CLIENT_ID=...              # Google sign-in (BACKEND side)
   NEXT_PUBLIC_GOOGLE_CLIENT_ID=...        # Same value (FRONTEND side, build-time)
   ```

   Do **not** set `BACKEND_INTERNAL_URL`. Leaving it unset tells `next.config.ts` to skip the `/api/*` rewrite — Vercel service routing takes over.

5. Complete the database checks below before starting a production build.

## Step 3 — Database preparation and upgrades

The backend build in [vercel.json](../../vercel.json) invokes
[the release script](../../backend/scripts/release_schema.py). The script
requires an existing PostgreSQL migration history. For a new, empty database,
provision an authorized connection to that empty database first. From the
reviewed backend checkout, run `alembic upgrade c20261214001` once to
initialize it before the first production build.

For an **existing** database, the normal production build checks the revision
in a read-only transaction. It stops if an upgrade is needed. Preview builds
skip database work and reject a migration request.

An approved production upgrade must target the exact reviewed revision.
For this version the one-build setting is
`AEGIS_RELEASE_SCHEMA_TARGET=c20261214001`. Leave it unset on subsequent
builds. The previous release value `a1022lf00001` cannot authorize this
upgrade. The release script also checks that the migration directory has
exactly one head and that it matches the pin.

Before changing that pin for another release, review the intervening
migrations and run [the release tests](../../backend/tests/test_release_schema.py)
on a disposable PostgreSQL database. The test fixture resets its own schema.
During an upgrade, lock contention or a failed preservation check stops the
transaction. If existing views have multiple defaults for an owner, resolve
that conflict before retrying. The migration never chooses a default on the
owner’s behalf.

## Step 4 — Smoke test

```sh
# Health endpoint
curl https://<your-app>.vercel.app/api/health
# Check status and db are both "ok" and version matches the server build.

# Frontend (HTML)
curl https://<your-app>.vercel.app
```

If `/api/health` returns 500 with `db_error`: `DATABASE_URL` is wrong, OR Neon hasn't woken up yet (free tier scale-to-zero). Wait 5 s and retry — Neon takes a moment on cold start.

Then open the app in a browser and run the [UAT acceptance checklist](./vercel-render.md#uat-acceptance-checklist) from `vercel-render.md`. Same 20 checks apply.

**Endpoints that will return 503 on this deploy (expected)**:
- `GET /api/reports/export.pdf` → "PDF export is disabled on this deployment"
- `GET /api/jobs/*` → "Job queue is not configured on this server"

These should NOT count as smoke-test failures — they're documented limitations.

## Step 5 — Tier choice

Compare your provider's current runtime limits, bundle size, pricing,
region and supported workloads with measured requirements. Use the
[container backend](vercel-render.md) for workloads requiring native
dependencies or a separate worker.

## Step 6 — Custom domain

Same as [vercel-render.md Step 5](./vercel-render.md#step-5--custom-domain-optional) — Vercel dashboard → Domains → add. After it propagates, update both `FRONTEND_URL` and `CORS_ORIGINS` in the env panel and redeploy.

## What's different from `vercel-render.md`

| Concern | vercel-render.md (Vercel + Render) | This recipe (services) |
|---|---|---|
| **Where backend runs** | Render container | Vercel serverless Python |
| **PDF export** | ✅ Works | ❌ Returns 503 |
| **Background worker** | ✅ Works | ❌ Returns 503 |
| **Long-running calls** | Verify service and proxy deadlines | Verify function and upstream deadlines |
| **Cookie auth** | Works (same-origin via rewrite) | Works (same-origin natively) |
| **Cold start** | Depends on the container policy | Depends on the function and database |
| **Migration step** | Auto (entrypoint runs alembic) | Read-only revision check, explicit target for upgrades |
| **Operational complexity** | 3 services (Vercel + Render + Neon) | 2 services (Vercel + Neon) |

## When to switch back

If you find any of these biting in production, switch to `vercel-render.md`:
- Users complain about cold starts
- PDF export becomes user-facing essential
- Representative AI calls exceed the configured request time limit
- You need scheduled jobs / background processing

For a separate backend, prepare the new service, check the database connection and switch the API route only after verifying sign-in and an authorized test read.

## Troubleshooting

- If FastAPI cannot be imported, compare the backend root, entry point
  and framework with [the service map](../../vercel.json).
- If an export dependency is missing, compare the deployed Python
  dependencies with the selected backend. Native PDF support and a
  long-running queue can require a separate container.
- A web CSV import can hit the upstream request limit before the route's
  5 MiB limit. Use smaller batches and check the [CSV guidance](../tutorials/02-import-transactions.md).
- For an authentication failure after a domain change, confirm that the
  login and API use the expected origin and cookie scope. Sign in again on
  the intended host. Do not paste cookies or credentials into reports.
- For a failed preview, inspect the exact commit and service logs. A
  refused schema upgrade is a separate production decision. Keep the
  migration target unset on preview deployments.
