# All-milestone execution evidence

> Historical evidence. Log names below refer to files from the original run.
> The raw logs are outside the repository. The recorded results are unchanged.

October 2, 2026 · local fictional owner pilot. [Workflow](../../plans/2026-10-02-all-m-workflow.md), [M3 contract](../../design/014-business-cash-operations.md), [M4 contract](../../design/015-workspace-line-capture.md). Implementation source is a dirty working tree on `agent/comet-asset-prompt`, based on `e2c4a9c`; HEAD alone does not identify this feature.

## Proven M3 checks

- Combined M0–M3 SQLite API suite: **54 passed, 3 PostgreSQL-only skips**; `cash-m0-m3-sqlite-r2.log`.
- Combined M0–M3 genuine PostgreSQL API suite: **57 passed**, including three concurrency cases; `cash-m0-m3-postgres-r2.log`. Each case uses a disposable schema in `aegis_cash_test`; it does not touch the public pilot rows.
- Populated M2→M3 migration preservation, repeat upgrade, unused downgrade/reupgrade and populated downgrade refusal passed on SQLite (`m3-migration-sqlite-r3.log`) and PostgreSQL (`m3-migration-postgres-r3.log`). IDs/values/payment links/import decisions/reservations and ordinary indexes survive; cash 940/close 900/headroom 800 remain exact.
- Task-local pilot was backed up before additive migration; `pilot-m3-upgrade.log`. Restored pilot checks prove all table rows, forecasts, business weeks, saved payload/hash and variance equal at that checkpoint; `m3-backup-restore.log`. Private disposable dumps remain outside the repo at `/mnt/data/aegis-all-m-2026-10-02/`. A later browser date edit changed October15→16 after this backup checkpoint; this proof is scoped to the saved backup, not that later edit.
- The finite verification runner actually executed lint, session checks and the production build with source hashes unchanged: [`workflow-m3/result.json`](workflow-m3/result.json). New navigation fixes triggered a final run: **192 backend passes, 3 PostgreSQL-only skips, lint/session/build pass**, with unchanged source hashes at each stage; [`workflow-m3-final/result.json`](workflow-m3-final/result.json). Subsequent M4 implementation needs its own final verification.

## Visible browser behavior

Controlled only the local Aegis preview at `http://127.0.0.1:3106/cashflow`, visible session “💰 Aegis business review”; the existing public landing was unchanged. Local fictional owner `release-preview@aegis.local`; no real channel or customer records.

1. Business X: linked receivable BX-104 to its existing once-only 90,000 plan; original IDs retained. Cash 89,000/close 98,000 remained unchanged and no extra plan appeared. The API acceptance test separately proves partial-payment/late-receipt conservation for this example.
2. Separate “Business M3 review · fictional”: checked5,000 opening and6,000 supplier expense on October5. Added a6,500 customer receivable, dueOctober8/expectedOctober9. Draft fields and native dates survive Escape/reopen; focus returns to Add/review trigger. Creation leaves cash5,000, close5,500. The weekOctober5–11 explicitly shows low−1,000 onOctober5 despite close5,500, with daily supplier/receipt sources; first week is partial and13calendar weeks render. [Initial456px capture](business-weeks-456.png).
3. Saved the October2–31 forecast before payments. Recorded and matched100 onOctober2; entered50 credit with reason; original6,500 remains immutable, effective6,450/unpaid6,350. Saved versus recorded cash atOctober2 is5,000 versus5,100, difference100 attributed to timing, residual0. Original end forecast5,500/reviewed5,450. [Comparison evidence](business-variance-dom.txt), [desktop capture](business-variance-desktop.png).
4. Changed expectation toOctober15 through Business review, thenOctober16 through the shared Upcoming plans date form; native dates persisted. Credits/cancellation stay in Business review; generic plan edits expose dates only for linked documents. Overview's document action correctly opens Business review.
5. Recorded a separate200 actual and matched that existing payment. Cash5,300, close5,450, daily low−700; unpaid6,150, credits50 and active matches300. Matching does not create another cash movement. Reload preserves these records, the October16 expectation and payment/credit history; [reloaded capture](business-documents-reloaded.png).
6. Measured1280px desktop,390px review dialog and320px document/payment/comparison views. Root scroll width equals viewport; daily tables scroll inside their container.390px dialogx17/width356,320px dialogx17/width286. [Payment dialog320](business-payment-dialog-320.png), [documents320](business-documents-320.png), [comparison320](business-variance-320.png). Visible focus, Escape/reopen and focus return exercised. Override reset afterwards; default panel measured456px. Fresh errors after07:25UTC were empty on final reload.

Tests additionally cover cancellation preserving actuals, undo matching/reversal, stale/retry/concurrent settlement, owner/account/currency isolation, whole credit, overdue expectations, Sunday boundaries, unknown anchors, stored account scope, anchor variance, incomplete provenance residual and corrupt snapshot rejection. These are executed API evidence; not all were repeated manually in the browser. No real mobile hardware or other browser engines were tested.

## Resolved failures and limits

Business and everyday helpers initially captured the shared clock at import time. Combined tests then rejected October10 fixtures as future against actualOctober2; resolving the shared clock when used repaired54/57checks without changing financial criteria. Retain first/R2 failed logs to distinguish this from product cash arithmetic.

The new migration harness initially omitted the reflected transaction's required `is_recurring` field, then used invalid reservation mode `reserve` instead of `reserved`. The corrected source-schema fixture includes both; fresh databases passed. These were harness errors, not migrations losing money. Reflection is needed because current workspace ORM includes columns missing in the old schema.

The local UI briefly connected new business components to the older M2 server and crashed on missing document state. A compatibility check now renders an unavailable state rather than calling absent data. Its source/type/build checks are captured; the fallback after the fix was not separately proven against a still-running old backend before upgrade. A transient dev-chunk syntax error also occurred during recompilation; a later served chunk passed syntax validation and subsequent reloads had no fresh errors. Its cause was not isolated.

## Proven local M4 checks

| Check | Executed result | Evidence |
| --- | --- | --- |
| Combined M0–M4 cash API, SQLite | 62 passed; 4 genuine-PostgreSQL-only skips | Cash SQLite log (`workflow-m4-final/cash_sqlite.log`) |
| Combined M0–M4 cash API, actual PostgreSQL 16 | 66 passed, including four concurrency cases | Cash PostgreSQL log (`workflow-m4-final/cash_postgres.log`) |
| Full backend regression | 200 passed; 4 PostgreSQL-only skips | Backend log (`workflow-m4-final/backend.log`) |
| Scoped cash/LINE lint, standalone types/session and production build | All executed stages pass; source unchanged throughout the run | [Full run result](workflow-m4-final/result.json) |
| Final narrow-layout change | Only Settings page and LINE component changed; backend/test/migration/CI sources unchanged. Types/session/build pass again; 41/41 pages | [Source delta](verification-delta.json), [final frontend result](workflow-m4-responsive/result.json) |
| M3/M4 migrations and workflow/rehearsal/restore scripts lint | Pass | Script lint (`migration-workflow-lint.log`) |
| Populated M3→M4 migration, SQLite/PostgreSQL | All previous values/IDs/links/snapshots and LINE history retained; legacy destinations null; repeat upgrade and unused downgrade/reupgrade pass; populated/history-after-unlink downgrade refused | SQLite (`m4-migration-sqlite.log`), PostgreSQL (`m4-migration-postgres.log`) |
| Fictional pilot upgrade and restored backup | All public application-table rows, forecasts, weekly values and saved payload/hash/variance equal | Upgrade (`pilot-m4-upgrade.log`), restore (`m4-backup-restore.log`) |
| Final visible browser warning/error interval | None after 08:20 UTC in this controlled tab | [Console](line-console-final.json) |

Full-run source hash: `a3553db24e2d9471cb6e93855c34900ca9b154d40201b44d4380064620b002f6`. Final layout source hash: `9ee17346071c794e19090c15baa464dfb4453bb5a006a02bc5719de62cb5b5b8`. These manifest hashes identify the dirty source used by selected checks; they are not release commits. Existing warnings concern Passlib crypt, the debts route regex, pytest discovery and Node module registration; no security certification follows from these passing checks.

The initial dedicated LINE suites passed 24 SQLite checks/1 PostgreSQL skip (`m4-line-sqlite.log`) and 9 actual PostgreSQL checks (`m4-line-postgres.log`). The first run's one failure was a test helper requesting `/state` instead of the actual workspace route, corrected without weakening its financial assertions. The final combined/full suites include these cases. M4 tests cover an intentional interruption after shared cash flush and before reply construction: no receipt/cash/audit/confirmed draft survives, and retrying the same event ID posts once. Delivery remains mocked in these tests.

### M4 visible Settings task

Controlled only `http://127.0.0.1:3106/settings`, visible session “💰 Aegis LINE setup”, the same fictional owner. The running server has no finance-channel secret/access token. It truthfully shows **Not connected** and **awaiting server setup**; no token, command or real message was entered.

- The chooser initially selects no workspace or account. Explicit Business X selection loads only its owned active THB account, still requiring account selection and a checkbox naming the destination. Keyboard Space toggles the checkbox; code generation stays disabled while setup is missing.
- Switching to Mina clears the previous account and confirmation before loading Everyday cash. Keyboard refresh retains the newly reviewed selection and temporarily disables controls until requests finish. Reload clears the unconnected selection and requires a new choice.
- Measured 1280px desktop, 320px and 390px. The first 320px check found `main.scrollWidth = 425` while root width was 320: clipped Settings tabs and a nowrap long button. Scoped wrapping/padding/button constraints repaired it. Final 320px main client/scroll widths are both 314; 390px both 384; desktop both 1206. Root widths match their requested viewport. The final 320px link button is 216px wide at x49 and wraps; all four tabs stay reachable.
- [Final desktop](line-destination-desktop-final.png), [320px repaired controls](line-destination-320-fixed.png), [390px](line-destination-390.png), [saved final state](line-destination-final.txt). The earlier [320px capture](line-destination-320.png) retains the actual failed layout. Temporary overrides were reset; the visible tab remains open as a deliverable.

The UI verifies unconfigured destination selection only. Linked-code generation, successful handshake, confirmation messages, queue states and real phone receipt were not manually exercised against a real channel; API/mocked-worker tests cover their local boundaries. These checks do not replace an independent owner task session or other-browser/real-device testing.

Backups `pilot-pre-m4.dump` and `pilot-m4.dump` stay outside Git at `/mnt/data/aegis-all-m-2026-10-02/`. The M4 restored comparison includes the later October 16 document date. Cash test fixtures use disposable schemas and the comparison is scoped to the application's public schema. No real customer database was migrated.

## Completion and learning boundary

The [criterion audit](completion-audit.md) maps every M0.1–M4.4 package and names each remaining gate. The [LINE pilot runbook](../../releases/2026-10-02-m4-line-capture.md) and [bounded connector research](../../plans/2026-10-02-next-connector-evidence.md) make the next work reviewable. Direct Meta developer pages returned 429; publisher collections provide limited technical evidence, not fully rechecked terms/pricing or a selected connector.

Saved a narrow reusable procedure in Aegis cash integration checks (local reference), linked from the skill entrypoint. Skill-creator structural validation passes; the cash/clock/migration/atomicity procedure has local execution evidence, but no independent skill forward-test or other-project validation was performed. Reversible backup and learning record remain outside the repo.

At this pre-review checkpoint, real authorized LINE use, a next-connector decision from that use, independent reviewer sign-off, owner comprehension feedback, remote CI and release rollout remained open. The subsequent review sections below close only the independent code/packaging review gates. No commit, push, tag, public app deployment, real credential change or external message occurred.

## Independent review and repaired-source verification

The owner authorized exactly one independent reviewer. Its first verdict reproduced four findings: unlocked historical adoption and legacy mutations, resource target omitted from retry identity, and saved variance using source anchors absent from the frozen forecast. All were repaired; the same reviewer now reports no actionable findings remaining within the reviewed repair scope. [Full verdict, failed reproductions and repairs](independent-review.md). Original retry/anchor cases independently reran:2 passed.

Final repaired source hash: `c96f75fc359be021ede5b04b864fc3a703bd7e306cb7b2d94e966aab2f2f3cca`. [Combined runner](workflow-review-repairs/result.json) executed71 cash SQLite passes/13 PostgreSQL-onlyskips,84 actual PostgreSQL cash passes,209 full backend passes/13 PostgreSQL-onlyskips, and scoped cash/LINE lint; all selected stages retained that source. New races observe actual PostgreSQL blocking, both valid serial orders, stable multi-row order, no losing revision/audit and matched-record protection across HTTP edit/delete, MCP edit and historical LINE undo.

The first repair run exposed a real chat-owner/FK lock inversion, fixed through scoped `FOR NO KEY UPDATE`; another test case required separate async request portals to model separate server workers. Failed logs are retained alongside the final passing checks; assertions were not relaxed. Old target-less resource audit keys remain immutable and ambiguous retries reject 409; newly reviewed actions use a new key.

The [11-file source delta](review-repair/source-delta.json) contains no frontend or migration change. Earlier responsive types/session/build and migration rehearsals therefore remain applicable to their unchanged inputs. The current-code restore comparison (`review-repair/restore-current-code.log`) passed all public application rows, forecasts, business weeks and saved payload/hash/variance equality before the later live-preview observation fixtures. These replace the pre-review code-check claim above; they do not replace its historical browser/restore checkpoint.

The exact local API was restarted once after the source-frozen gates passed. Its [health](review-repair/api-reloaded-health.json) is healthy; the unchanged 1.0.0 health version is not a new release tag. The [live authenticated preview probe](review-repair/live-preview.json) creates two labeled fictional workspaces under the existing local owner: a 65.00 matched historical record is preserved after refused legacy edit/delete; same-target retry returns its original result while a second document rejects 409 and stays open; saved 5,000 versus recorded 5,500 attributes 500 to opening changes and 0 to unexplained, keeping the saved payload unchanged. No real credentials/channel/messages were involved. The script remains task-local outside Git. These extra fixtures occurred after the restore comparison, so that equality proof retains its earlier checkpoint.

Visible browser at `127.0.0.1:3106/cashflow`, session “💰 Aegis review fixes”, retained tab: selected the labeled saved-balance workspace, saw document A cancelled / document B open, opened Saved forecast review through October 2, and verified the 500 opening change / 0 unexplained result. [Amounts screenshot](review-repair/live-comparison-values.png), [explanation screenshot](review-repair/live-comparison-explanation.png), [visible DOM](review-repair/live-comparison-dom.txt), [fresh console](review-repair/live-console.json). No new viewport override or frontend source edit; this final observation complements the earlier responsive checks.

Verified recovery steps were appended to the existing Aegis cash-integration skill reference and structurally validated, with a reversible backup. The independent agent reviewed product code, not the skill’s future behavior. Owner comprehension is now requested but not answered; the earlier real-channel/HTTPS-target question also remains unanswered. Review is closed; real LINE pilot/actual-use connector decision, owner tasks, remote CI and application release remain open.

## Container installation and final resource state

The [fresh container rehearsal](container-rehearsal/README.md) built and started the locked backend and canonical-changelog frontend on Linux/amd64. It observed empty-database migrations, four API workers/Redis, standalone same-origin auth/assets and fictional personal/business/capture invariants. Two actual packaging failures were repaired and re-reviewed by the same authorized agent. Failed build/probe logs remain retained; fixture corrections did not change application money rules. The ordinary ARQ worker booted idle; rendering/delivery and its inherited HTTP healthcheck are not certified by that observation.

Only `.github/workflows/test.yml` differs in the earlier runner manifest; application, test and migration source remains identical. Packaging has a separate [final input manifest](container-rehearsal/inputs-final.json) and [runtime proof](container-rehearsal/runtime-proof.json). The current runner-scope hash is `5ae04b2558adcd84538beb4e86686deca647e9053aa7b51756ae30f48bf52558`; previous executed regression evidence retains its exact `c96f75fc…` inputs and is not relabeled as a new test run.

The interrupted turn left both the disposable installation and original transient preview stopped. [Scoped cleanup](container-rehearsal/cleanup.json) removed only the five labeled release-check containers, their disposable volumes and two empty networks. Reviewed images, evidence and original pilot data remain preserved. The preview is not currently running. Packaging recoveries were saved in the existing Aegis skill and structurally validated; no independent skill forward-test was performed. Full Compose/TLS, ARM64, remote CI/security/publishing and the original owner/real-LINE requirements remain open.

Final reconciliation also repaired the Compose worker's inappropriate inherited HTTP healthcheck. [The separate heartbeat rehearsal](container-rehearsal/worker-health.json) passes absent/running/gracefully stopped checks and effective Compose configuration. The same reviewer signed off; application/image/lock source remains unchanged and [the operational delta](container-rehearsal/worker-health-delta.json) contains only this Compose change. The fresh worker/Redis/network were removed. This does not prove job execution or faster abrupt-failure detection than the existing heartbeat expiry.


## Actual Compose/local HTTPS follow-up

The resumed goal exposed a remaining deployment check: the actual base/prod Compose startup, rather than individually launched images. A fresh empty-database run reproduced concurrent API/worker migrations and an API restart. The worker now waits for backend health; the same authorized reviewer approved that single change. A second empty-volume run had zero restarts and completed API migrations before worker startup. Verified local-CA TLS, production session-cookie flags, seven pages/39 assets and fictional personal/business cash assertions then passed. [Execution, retained failure, source delta and cleanup](compose-local-tls/README.md). Current operational manifest is `46523a93f9b03c24e5c24a5cdba0b8d118a3ed7beebdfada3aaec3cf040eac56`; only Compose changed since the previous worker probe. No application/test/migration/image source or old regression result was changed.

All exact test Compose resources were removed. This closes the local actual-Compose/local-TLS check; public-domain ACME, multi-replica migration locking, remote CI/release, real LINE and owner comprehension remain separate. Authentication succeeded with a retained trapped password-library version diagnostic, so this is not a warning-free runtime claim. The goal is active after resumption, with a fresh external-impasse audit; see the current resume state. Verified first-boot recovery was added to the existing Aegis skill with backup and structural validation, not an independent skill forward-test.
