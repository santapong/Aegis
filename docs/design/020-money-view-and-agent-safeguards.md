# 020 · Money views and AI agent safeguards

This decision updates [the original view and provider design](016-config-driven-views-mcp-openai.md).
The Linux app shares the reporting code. Its offline package excludes the AI
routers, provider SDKs and MCP process. See the [desktop release boundary](../releases/desktop-v0.1.0-6/README.md) and [web AI guide](../tutorials/03-using-the-ai-assistant.md).

## Which records count

The owner opening a ledger changes the source of actual transactions. Money
views and agent queries use the same signed effects as financial reports.
The compact read checks grouped control postings against each projection.
A missing or inconsistent projection blocks the read. This avoids loading
account names and evidence for every chart row. A request can reuse one
verified date window for smaller widgets, scoped to the same owner.

Opening balances and internal transfers have no income or expense effect.
Refunds reduce spending. Reviewed THB history counts once. Unreviewed
legacy rows, migrated duplicates and separate cash workspaces stay out of
personal totals. Before cutover the personal transaction table remains
the source of actuals. A seven-day window includes today plus six prior days.

Each budget shows its own applicable expenses. A combined total counts a
given movement once across overlapping limits. An unconfirmed limit cannot
be compared to a THB ledger until its currency is reviewed. Currency
settings do not perform exchange-rate conversion. The agent separates
mixed portfolio and plan totals by currency. Projections use only scheduled
occurrences in the forecast currency and within each plan's dates.
Historical averages plus scheduled amounts are estimates. An existing
recurring expense can already contribute to the average.

## Provider configuration

Only the configured destination for a provider can receive its credentials.
The application rejects arbitrary URL overrides before an SDK call and
disables redirects. Optional alternatives for Custom and Ollama require
an exact match in the operator's JSON setting. For example, a local model
on the application host could be approved with this environment entry.

```dotenv
AI_KEYLESS_ENDPOINTS={"ollama":["http://127.0.0.1:11435/v1"]}
```

An alternative receives a placeholder credential. It can still receive
the owner's chat and financial context, so approve only trusted model
services. Use HTTPS for remote services. To use credentials with a custom
gateway, configure it as the primary `CUSTOM_AI_BASE_URL`. Old unapproved
saved URLs must be cleared or replaced in Settings. Usage history remains
available even when live model pricing is unavailable.

The change adds no model call or prompt-cache key. A revised view tool
description may cause an initial prompt cache miss. Only an explicit tool
incompatibility enables the existing fallback that sends a financial
summary and saved view names. A generic provider error ends the request
without that extra call. Responses and logs use fixed provider diagnostics.

## Approval and retries

The response sent to the owner contains a signed confirmation for each
action. It binds the owner, action, fields, proposal ID and expiration.
The client must forward the payload unchanged. Pending proposals from an
older build or a previous signing key must be regenerated. An unused
proposal expires after 30 minutes. Applying it serializes writes for the
owner and commits the resource and replay receipt in one transaction.
A retry of the same accepted proposal returns the existing result.

The summary discloses a change to the default dashboard, the goal's
starting balance and deadline, or the amount, currency and schedule to be
saved. A pending budget or goal must be proposed again after a change of
ledger currency. Values that exceed storage precision are rejected before
the owner is asked to confirm.

Create operations reject an occupied view slug. An explicit edit or MCP
upsert can still update it. Bulk setup previews validate references without
writing, and the actual transaction checks ownership again.

## Regression checks

Run `pytest -q tests/test_money_activity.py tests/test_ai_endpoint_policy.py
tests/test_agent_approval.py tests/test_mcp_v2.py` from the backend.
Use the project's disposable PostgreSQL databases to include the grouping
and concurrent confirmation tests. The provider tests use doubles and
fictional records. They do not establish compatibility with live providers.
