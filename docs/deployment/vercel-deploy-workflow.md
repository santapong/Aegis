# Vercel preview and production workflow

The Ubuntu desktop edition opens locally. Its release tag does not run
the [server release workflow](../../.github/workflows/release.yml).
This guide covers only the web application.

## Workflow overview

The checked-in [Vercel configuration](../../vercel.json) defines a Next.js
frontend and a FastAPI backend, with routing rules at the repository root.
The [manual workflow](../../.github/workflows/deploy-vercel.yml) also builds
from the root. A standalone frontend project uses different settings.

## Two ways to deploy

| Trigger | What happens |
| --- | --- |
| Existing Git integration | A push to the PR branch can produce a preview independently of the GitHub Actions test result. The production branch has its own promotion path. |
| Authorized manual dispatch | The workflow chooses a preview by default. Selecting production changes the destination, build settings and smoke test. |

### Review a preview

1. Confirm the project, source repository, feature branch and complete
   commit SHA on the provider's deployment record.
2. Compare the deployment status with the [pull-request test workflow](../../.github/workflows/test.yml).
   Both should correspond to the current head.
3. Check the build output for each service. A preview skips schema work.
   Do not pass a production migration target into a preview.
4. Inspect public routes and, when authorized, exercise an isolated account
   against a disposable database. Keep preview protection enabled.
   A completed build does not demonstrate that an owner's data is available.

For the desktop PR, the demo page's external font lookup failed on Vercel
even though the GitHub frontend job passed. The demo and docs now share
the bundled Syne Latin font. See [the font notice](../../frontend/public/fonts/NOTICE.md).

### Manual workflow

The dispatcher accepts a Boolean production input. The workflow uses the
configured organization, project and token references and a pinned CLI.
It pulls the selected build environment, builds locally in the runner
and deploys the prebuilt output. Do not export those environment files or
put credentials into a PR, log or handoff.

The production-only smoke test checks a specific public alias and compares
its reported backend version with the frontend package version. Verify the
alias and intended project before a fork or other deployment uses this
workflow. A preview does not run that production probe.

## Production decision

Treat a merge into `develop`, a desktop release tag, a server image release
and production promotion as separate decisions. Before a production build,
follow the [database preparation procedure](vercel.md#step-3--database-preparation-and-upgrades).
Record the intended revision, approved environment, backup, restore check
and owner of the rollback decision. Never retry a failed schema change
until the actual database state has been reconciled.

For a separate container backend, follow the [split deployment guide](vercel-render.md).
