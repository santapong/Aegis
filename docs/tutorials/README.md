# Aegis guides

Choose the guide for the place where your records live.

| Goal | Desktop | Web |
| --- | --- | --- |
| Install or sign in | [Ubuntu installation](../../desktop/README.md) | [Local setup](../../README.md#quick-start) |
| Record an expense | [First entry](01-getting-started.md#on-ubuntu) | [First entry](01-getting-started.md#on-the-web) |
| Import a statement | [Desktop CSV](02-import-transactions.md#desktop-import) | [Web CSV](02-import-transactions.md#web-import) |
| Review totals | [Money views](04-money-views.md) | [Money views](04-money-views.md) |
| Back up or restore | [Encrypted vault](../../desktop/README.md#back-up-restore-or-remove) | [Server data](06-deploy-production.md#6--backups) |
| Update an existing copy | [Upgrade by installation method](../../desktop/README.md#upgrade-an-existing-installation) | [Schema checks](../deployment/vercel.md#step-3--database-preparation-and-upgrades) |
| Ask about spending | Use local reports | [AI agent and approvals](03-using-the-ai-assistant.md) |

## For operators and developers

- [Production checklist](06-deploy-production.md) and [deployment choices](../deployment/README.md)
- [Database compatibility](../databases.md) and [cache behavior](11-caching.md)
- [Google sign-in](../deployment/README.md#google-sign-in-optional) and [LINE operations](../deployment/line-ledger-operations.md)
- [MCP setup](../../README.md#mcp-server-aegis-mcp), [provider restrictions](../design/020-money-view-and-agent-safeguards.md) and [application architecture](../architecture.md)
- [Desktop release record](../releases/desktop-v0.1.0-6/README.md) and [project checks](../../README.md#testing)

The running web client also offers searchable guides under `/docs`, including
trips, debt repayment, accounts, requests to the API and self-hosting.
