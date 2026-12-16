# Import transactions from a CSV

**Keep the original statement.** Make a backup first and work on a copy.
These instructions cover the personal transaction list. Cash planning and
[tracked statement reconciliation](../line-money-workflow.md) use different
flows. Importing the same range twice can duplicate records.

## Prepare a small sample

Use a UTF-8 file with one header row, calendar dates in `YYYY-MM-DD` format,
plain decimal amounts and explicit income or expense types. In a disposable
THB ledger the following sample should add two transactions, 1,000.00 income
and 125.25 spending.

```csv
date,type,amount,category,description,currency
2026-12-01,income,1000.00,Work,Example payment,THB
2026-12-02,expense,125.25,Food,Example lunch,THB
```

Open **Transactions → Import CSV**, select the file and check the complete
preview. Match the source count, dates, currency, categories and sign of
each amount. Remove running balances and summary lines first. A bank credit
can represent a refund or transfer. Review its meaning before treating it as income.

## Desktop import

- Keep batches to at most **2,000 rows** and below **1 MiB** including
  upload overhead. Split large files into non-overlapping date ranges.
- Use `date` and `amount` or use `date` with separate `debit` and `credit`
  columns. With debit/credit, put one positive amount in exactly one column.
- Include `type` for an unsigned amount. Without it a positive amount is
  income and a negative amount is an expense. Use at most two decimal places.
- If a `currency` column is supplied, every entry must match the vault.
  No conversion is performed. Use a consistent category for budget matching.
- An invalid row blocks the batch. Correct the source file and preview again.
  In a test profile, change one date to `2026-02-30` and verify nothing was added.

## Web import

The web preview accepts common aliases such as `transaction date`, `memo`
and `value`. The route has a **5 MiB** file limit. An upstream request limit
can be smaller. A missing date can be filled with today's date, so always
provide an explicit date. Normalize amounts and currency before upload.
Do not rely on a currency column to convert or validate web amounts.

The web preview can omit unparseable rows. Compare **valid rows** to the
source count before confirming. Check the reported imported and skipped
counts and any row errors after confirmation. Reconcile the saved records
before retrying a partial result. Do not resubmit the whole file blindly.
After ledger cutover the legacy confirmation route refuses new writes.
Use the account-aware review and matching workflow instead.

## Verify and recover

Select December 2026 for the worked example. With only the two sample
entries, the net change should be **874.75**. Sort by date, inspect the
first and last entry and compare totals to the statement. If a retry
would duplicate data, stop and compare the backup with the current file.
A desktop restore replaces the entire vault. Preserve any newer entries
before choosing a [recovery point](../../desktop/README.md#back-up-restore-or-remove).
