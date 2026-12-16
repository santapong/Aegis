# Aegis deployment guide

For one Linux computer, start with [Aegis Desktop](../../desktop/README.md).
Its installer opens a local vault. You do not need a hosting account, a
server database, Redis or a public domain.

## Choose a web deployment

The web application has a Next.js frontend and a FastAPI backend. Start
with a disposable database, verify an end-to-end request and choose the
production target separately.

| Recipe | Request path | Data and operations |
| --- | --- | --- |
| [Vercel services](vercel.md) | Root service rules route the frontend and API | PostgreSQL with a guarded build-time schema check. Verify serverless feature availability. |
| [Vercel and Render](vercel-render.md) | Next.js forwards API requests to a separate service | Container backend with PostgreSQL. Plan any background worker separately. |
| [AWS](aws.md) | Frontend and App Runner or ECS | RDS PostgreSQL and the selected secrets store |
| [GCP](gcp.md) | Frontend and Cloud Run | Cloud SQL and the selected secrets store |
| [Self-hosting](self-hosted.md) | Container services on your host | Persistent database volume, backups and operator-managed upgrades |

Read the [Vercel workflow](vercel-deploy-workflow.md) and
[production checklist](../tutorials/06-deploy-production.md) for release
boundaries. A desktop tag publishes no container image, changes no server
credential and grants no database access.

## Architecture (all recipes)

Browser requests normally use the same origin. With both services on
Vercel, the [root configuration](../../vercel.json) maps `/api/*` to
the backend. With a separate backend, [Next.js](../../frontend/next.config.ts)
uses `BACKEND_INTERNAL_URL`. Direct cross-origin requests require deliberate
cookie, origin and CORS configuration.

## Common environment variables

### Frontend

| Variable | Scope |
| --- | --- |
| `BACKEND_INTERNAL_URL` | Set for a separate backend. Leave unset for the combined Vercel project. |
| `NEXT_PUBLIC_API_URL` | Optional direct browser-facing API origin. Prefer relative URLs for the usual same-origin deployment. |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | Optional Google sign-in client ID. It must match the backend setting. |

### Backend

| Variable | Scope |
| --- | --- |
| `DATABASE_URL` | Use a persistent server database. A desktop vault cannot be used as this URL. |
| `JWT_SECRET_KEY` | Private signing material. Keep it out of client code and source control. |
| `CORS_ORIGINS` | Limit cross-origin requests to intended clients. |
| `AI_PROVIDER` and provider-specific settings | Optional. See [provider destinations and credentials](../design/020-money-view-and-agent-safeguards.md#provider-configuration). |
| `STRIPE_SECRET_KEY` and webhook settings | Optional. Isolate test and live configurations. |

Use the [backend template](../../backend/.env.example) as a reference.
Store real values in the authorized environment.

## Google sign-in (optional)

Aegis supports Google ID-token sign-in alongside email/password. The flow:

![Google sign-in (optional)](../diagrams/deployment-readme-google-sign-in-optional.svg)

<sub>Diagram source: [deployment-readme-google-sign-in-optional.mmd](../diagrams/src/deployment-readme-google-sign-in-optional.mmd)</sub>

To enable it on any of the recipes:

1. Go to [Google Cloud Console → APIs & Services → Credentials](https://console.cloud.google.com/apis/credentials).
2. **Create credentials → OAuth client ID → Web application**.
3. **Authorized JavaScript origins**: every URL the frontend loads from. For a Vercel deploy this means `https://your-app.vercel.app`, your custom domain, *and* `http://localhost:3000` for local dev. Vercel preview-deploy URLs change per-PR, so add a wildcard pattern if you need them.
4. **Authorized redirect URIs**: leave blank — Aegis uses the ID-token flow (Google Identity Services), not the redirect flow. The button issues a credential client-side and POSTs it to `/api/auth/google`.
5. Copy the **Client ID** (looks like `XXXX.apps.googleusercontent.com`).
6. Set `GOOGLE_OAUTH_CLIENT_ID` on the backend and `NEXT_PUBLIC_GOOGLE_CLIENT_ID` on the frontend to the same value. Both are required.
7. Redeploy. The Google button appears on `/login` and `/register` automatically; if either env var is missing, the button hides gracefully and the email/password form remains usable.

Auto-link behavior: if a Google account's email matches an existing email/password user, the next Google sign-in attaches the Google `sub` claim to that user. The original password keeps working — there are now two ways to log in.

## Health check

Request `GET /api/health` through the intended public origin. Check the
expected application version, `status: ok` and `db: ok`. Investigate a
degraded response before rollout. A healthy process alone cannot verify
sign-in, a financial write, a model or a backup restore.

## Database migrations

The [container entrypoint](../../backend/docker-entrypoint.sh) waits for
the database and runs `alembic upgrade head`. Avoid racing multiple
upgraders. Have one migration owner, a verified backup and a recovery
point before a rollout.

The [combined Vercel procedure](vercel.md#step-3--database-preparation-and-upgrades)
uses `backend/scripts/release_schema.py`. Preview builds skip database
work. Production checks the reviewed schema and needs an explicit target
for an upgrade. Verify the migration on a private copy first. For LINE
and tracked ledger changes, use the [ledger runbook](line-ledger-operations.md).
