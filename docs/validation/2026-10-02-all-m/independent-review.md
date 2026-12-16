# Independent cash review

> Historical evidence. Log names below refer to files from the original run.
> The raw logs are outside the repository. The recorded results are unchanged.

October 2, 2026. The owner explicitly authorized **one independent reviewer**. Agent `/root/independent_cash_review` reviewed the M0–M4 cash extension against the final responsive source manifest, including shared older cash boundaries; 29 relevant source hashes matched. No other agent was used. The first verdict was **changes requested**, with four reproduced findings on guarded disposable PostgreSQL schemas.

| Priority | Finding | Repair and current verification state |
| --- | --- | --- |
| P1 | Legacy unlocked edits could change an assigned 65.00 record to 10.00 after it had been matched for 65.00, without a cash revision change | Shared conditional transaction claim across adoption, HTTP edit/delete, MCP edit and historical LINE undo; two serial orders and actual PostgreSQL lock waits tested. Independent repair review passed; combined regression gates passed. |
| P1 | Two workspaces concurrently reported adopting the same historical record; the last writer moved it out of the first | Shared row claim and stable sorted IDs for multi-record adoption; loser must return 409 with no revision/audit. Independent repair review passed; combined regression gates passed. |
| P2 | Operation/body retry hash omitted route target; a request to documentB returned documentA’s success | Resource ID added to every resource-target mutation hash. Same-target replay remains identical; different-target use returns409. Old target-less audit hashes stay immutable and ambiguous retries return 409; refreshed deliberate actions use a new key. Independent repair review passed; combined regression gates passed. |
| P2 | Snapshot counterfactual included later source anchors that the saved forecast had not used, attributing a known 500.00 opening difference as unexplained | Use immutable `forecast.base.anchors`, consistent with displayed saved cash effects. Payload/hash remain unchanged. Independent repair review passed; combined regression gates passed. |

The reviewer’s [original failing cases](independent-review-original/test_review_repro.py), race log (`independent-review-original/postgres-races.log`) and anchor log (`independent-review-original/snapshot-anchor.log`) are retained. Their after-read race barriers intentionally cannot complete under the repaired serialization boundary; permanent regressions observe actual PostgreSQL blocking and test both allowed serial orders instead.

The first repair run passed9 SQLite cases (9 PostgreSQL-only skips), and16 PostgreSQL cases with2 LINE-race failures. The real contention tests exposed an owner-lock/foreign-key cycle: chat held `users FOR UPDATE` while waiting for a cash transaction; adoption held that transaction while its cash/audit records needed a foreign-key share lock on the owner. Chat owner serialization now uses `FOR NO KEY UPDATE`, verified by PostgreSQL SQL compilation; this still excludes competing owner locks while permitting foreign-key `KEY SHARE`. The failed log is retained; a focused rerun and combined gates must confirm the remedy. This failure did not justify restarting the healthy database or weakening the race assertions.

Covered initial-review scope: shared cash writer/forecast, adoption/matching/reversal, recurrence, imports, purpose/installments/alerts; M3 documents/weeks/snapshots; M4 linking/confirmation/outbox/undo; schemas, migrations, clients and authenticated frontend state. No further actionable frontend/migration finding emerged within that reviewed scope. Real LINE delivery, uncoached owner comprehension, remote CI/release and MySQL remain unverified. A local code review cannot close them.

## Repair re-review verdict

The same reviewer returned **no actionable findings remaining within the reviewed repair scope**. All 343 manifest entries matched source hash `c96f75fc359be021ede5b04b864fc3a703bd7e306cb7b2d94e966aab2f2f3cca`. The original retry and anchor reproductions independently reran successfully: 2 passed (`review-repair/independent-originals-passed.log`). The reviewer inspected the actual-contention LINE race result: 2 passed (`review-repair/line-lock-postgres-r3.log`). No source was modified during review. This verdict was delivered while the combined regression workflow was still running.

R2 fixed the actual owner/FK deadlock and passed the assignment-first LINE case. Its remaining legacy-first failure stalled before the competing SQL statement: a synchronous database callback in one async TestClient portal prevented the next request entering that same event loop. R3 gives LINE its own request portal to model separate workers; both serial orders now observe actual PostgreSQL contention and pass without reducing the assertions. The original failed logs remain retained.

The current-code restored-pilot check also passes all public table rows, forecasts, weeks and saved payload/hash/variance equality: restore log (`review-repair/restore-current-code.log`). It preceded any additional live-preview fixture introduced for final observation.

## Combined verification completed

[Source-frozen runner](workflow-review-repairs/result.json):71 cash SQLite passes/13 PostgreSQL-onlyskips,84 actual PostgreSQL cash passes,209 full backend passes/13 PostgreSQL-onlyskips; cash/LINE lint passed. All selected stages retained the inspected source hash. Frontend/migrations are unchanged by the repair ([delta](review-repair/source-delta.json)); their preceding browser/build/type/migration checks retain that scope. The runner’s immutable result leaves external-review fields at their initial “pending”; this separate signed-off evidence and `handoff-checks.json` reconcile actual later events. No remote CI or release was inferred.

## Container packaging re-review

The same single authorized agent reviewed the later packaging repair; no additional agent was spawned. Verdict: **no actionable findings in the packaging repairs reviewed**. Scope: frontend Dockerfile/context exclusions, Makefile, all Compose frontend contexts, both publishing workflows, backend Dockerfile and CI dependency installation. The changelog copy matches `/CHANGELOG.md`; the frontend context excludes unrelated root files, local dependencies/output and environment files.

Independent offline exports passed: 84 runtime and 103 CI requirements are pinned and hashed, including SQLAlchemy 2.0.49 and psycopg2. Inspected identities: frontend Dockerfile `080ded9b…`, backend Dockerfile `de42d71a…`, test workflow `325d57ef…`. Application files match the earlier cash repair manifest; only its test-workflow entry now differs. The agent retained source unchanged and observed successful frontend R3/backend R2 build logs. Subsequent actual startup/migration/proxy and fictional cash checks were executed by the implementer, separately recorded in [container evidence](container-rehearsal/README.md). Neither verdict certifies remote CI, publishing, real LINE delivery or owner comprehension.

The same reviewer then inspected the observed worker health mismatch repair: Compose uses ARQ's Redis heartbeat rather than the backend image's HTTP probe. Verdict: **no actionable findings** at Compose hash `0477670786f5490d958845c8a4300a3840df26b8267292fcb9f2e7a4d9ef9553`. The [retained probe](container-rehearsal/worker-health.json) executes absent/running/gracefully stopped worker checks. Existing heartbeat expiry can delay detection after abrupt failure by about an hour. Job execution and release readiness remain separate. The reviewer changed no files or delegation scope.


## Compose first-boot migration ordering

The same single authorized reviewer inspected the worker backend-health dependency at Compose SHA `e602fc50d1f2d077c86606993cdd55741d7051370926fa0a5f45aabf07e8d43a`, after an actual empty-database Compose run reproduced concurrent Alembic version-table creation and an API restart. Verdict: no actionable findings in the startup-order repair. Backend finishes migrations before HTTP health becomes available, and the graph has no dependency cycle. The reviewer inspected the fresh repaired states/logs: API reached `a1002cf00004`, worker was already at head, six services ran with zero restarts and no startup tracebacks. [Rehearsal](compose-local-tls/README.md). The verdict is bounded to this single-backend Compose order, not migration locks across replicas or independently launched containers. The later executed TLS/cash assertions and trapped auth diagnostic are recorded separately from code review. No files were edited by the reviewer and no additional reviewer was spawned.
