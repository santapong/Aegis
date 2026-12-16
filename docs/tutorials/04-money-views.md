# Compare spending in saved money views

A money view stores a layout and filters. Opening the view reads your
records again. Exporting YAML saves the layout. It does not back up the ledger.

## Make a copy first

1. Open **Money views** on desktop or the web dashboard.
2. Choose **Presets** and keep **Set applied preset as default** off while
   experimenting. Start with the overview or the 50/30/20 layout.
3. Select **Edit YAML** to inspect the date range, category filters and
   widgets. Keep a copy before an intentional edit. Save with a distinct
   identifier if you want to preserve the original.
4. Reopen the view and check the title, date range and totals. If a saved ID
   is already taken, pick a new one. Creating a view will not overwrite it.

The web app also offers **Build with AI** when configured. Review the
[provider and approval rules](03-using-the-ai-assistant.md) first.

## Explain a difference

| Observation | Check |
| --- | --- |
| A payment is absent | Verify the date, selected trip, category, tags and owner. Check that a tracked entry was posted. |
| Seven days looks short | Today counts as one day, plus the previous six dates. |
| Two limits each show the same purchase | A 100 expense can count toward both limits. Combined spending is still 100. Two 200 limits then show 300 remaining overall. |
| A refund appears as a credit | It reduces the spending effect. Transfers and opening balances do not add income. |
| A requested currency stays unchanged | A view does not perform foreign exchange. Mixed holdings can require separate displays. |
| A chart requests a shorter interval | Reduce the date window or select a coarser time interval. |
| A budget shows a currency notice | Check its units before comparing it to a THB ledger. |

Use the [reporting design](../design/020-money-view-and-agent-safeguards.md)
for cutover rules and [the desktop guide](../../desktop/README.md) for
local backup and recovery.
