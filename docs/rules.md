# Rules for querying the warehouse

Each rule comes with the reason, so you can tell when it applies. Table and column names are in
[schema.md](schema.md).

1. **Write Snowflake SQL, with full table names.** The warehouse is Snowflake, not Postgres. Name every
   table in full, e.g. `RETAIL_MEDALLION.POWERBI.FACT_SALES`, so the query works whatever database or
   schema the connection starts in. Write names unquoted (Snowflake stores them in upper case; a
   quoted lower-case name like `"fct_sales"` would not be found).
2. **Use the transaction date.** Join `FACT_SALES.DATE_KEY` to `DIM_DATE.DATE_KEY` and filter on the
   `DIM_DATE` columns. Trading is reported by the day the sale happened. (`FACT_SALES.SALES_DATE` is
   the same day as a date, handy for display; for periods, filter on `DIM_DATE`.)
3. **Weeks are ISO weeks.** A week starts on Monday and belongs to the year that holds its Thursday,
   so use `ISO_WEEK` with `ISO_YEAR`, never with `CAL_YEAR`. Quarters and months use `CAL_YEAR` with
   `CAL_QUARTER` or `CAL_MONTH`.
4. **Join dimensions on their surrogate keys.** Join `DIM_ITEM` on `ITEM_KEY` and `DIM_STORE` on
   `STORE_KEY`. There is one row per item and per store, with no history of past values, so grouping
   by `CATEGORY`, `REGION` and so on always uses today's values.
5. **Use the `NET_SALES` column for Net Sales.** The warehouse already computes it as `GROSS_SALES` −
   `DISCOUNT_AMT` on every line, so `SUM(NET_SALES)` is correct and simpler than recomputing it.
6. **There are no returns.** `FACT_SALES` holds sales only, so every line is a sale and there's nothing
   to net off. If a question asks about returns or refunds, say the warehouse doesn't record them.
7. **Never add stock across days.** `FACT_INVENTORY` is a daily snapshot: the same units appear again
   on every day they're on hand, so summing a period counts them many times. Add stock across items
   and stores on one day; for a period, use the last day of the period that has a snapshot (see
   metrics.md).
8. **Data runs up to the latest sale.** The calendar in `DIM_DATE` runs to 2027-12-31, well past the
   data, so don't use its last date. The latest loaded day is `MAX(DATE_KEY)` in `FACT_SALES` (in
   `FACT_INVENTORY` for stock). "Today" in a question means the day after that, and "last week",
   "this month" and so on are counted from it, not from `CURRENT_DATE`.
9. **Guard every division.** Wrap the divisor in `NULLIF(…, 0)`, e.g.
   `SUM(NET_SALES) / NULLIF(COUNT(DISTINCT TRANSACTION_ID), 0)`, so an empty period gives an empty
   result instead of an error.
10. **No rows means no data, not zero.** If a period (or the prior year it's compared with) has no rows,
    say the data doesn't cover it instead of reporting 0. The data doesn't go back as far as the
    calendar does, so early periods and their prior years can be empty.
