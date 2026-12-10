# Metric definitions

The business's own definitions. Use these formulas exactly. Each definition sits on one line. Columns
are in [schema.md](schema.md): sales measures come from `FACT_SALES`, stock from `FACT_INVENTORY`.

## Base measures
- **Gross Sales**: sum of `GROSS_SALES`.
- **Discount**: sum of `DISCOUNT_AMT`.
- **Net Sales**: sum of `NET_SALES` (equal to Gross Sales minus Discount; see rules.md).
- **Units**: sum of `SALES_QTY`.
- **Transactioncount**: count of distinct `TRANSACTION_ID`.
- **Active Stores**: count of distinct stores (`STORE_KEY`) with non-zero Net Sales in the period.

## Derived measures
- **ABV** (Average Basket Value): Net Sales ÷ Transactioncount.
- **UPT** (Units per Transaction): Units ÷ Transactioncount.
- **ASP** (Average Selling Price): Net Sales ÷ Units.
- **Discount %**: Discount ÷ Gross Sales. A rise is usually bad news.
- **Sales per Store**: Net Sales ÷ Active Stores.
- **Running Total in Quarter**: cumulative sum from the first day of the quarter (`QUARTER_START_DATE`; `DAY_OF_QUARTER` counts the days).
- **Contribution %**: a row's Net Sales ÷ Net Sales of all rows at the total level.

## Cost and margin
- **COGS** (Cost of Goods Sold): sum of `COGS_AMT`.
- **Gross Margin**: Net Sales minus COGS.
- **Gross Margin %**: Gross Margin ÷ Net Sales.
- **Profit**: not available. True profit also needs operating costs (staff, rent, marketing…), which the warehouse doesn't hold. When asked for profit, say so and offer Gross Margin instead; never present Gross Margin as profit.

## Stock
- **Stock Units**: sum of `ON_HAND_QTY` on one day, across whichever items and stores are asked about.
- **Stock Value**: sum of `STOCK_VALUE_AT_COST` on one day (stock valued at cost).
- **Stock at period end**: for a period, take Stock Units or Stock Value on the last day of the period that has a snapshot, never a sum over the days (see rules.md).
- **Average Stock**: for a period, the average of the daily Stock Units (or Stock Value) totals.

## Prior year
- **PY**: the same metric one year earlier, matched on the same ISO week and day of the week (`ISO_YEAR - 1`, same `ISO_WEEK`, same `ISO_DAY_OF_WEEK`), so 1 Jan 2026 compares with 2 Jan 2025. Don't use `SAME_DATE_PRIOR_YEAR` for PY: it matches the calendar date, which falls on a different weekday.
- **YoY**: this year minus PY.
- **YoY %**: YoY ÷ PY.
- **Like for Like**: for a period still in progress, compare only the days that have happened this year.

## Item performance bands (Report 2)
- **Performance Band**: rank items by Net Sales over the period, highest first, and take a running share of total Net Sales. Band A is the first 80%, Band B the next 15%, Band C the last 5%, and Band D items with zero or negative Net Sales.
- **Band recalculation**: bands are recalculated for whatever is filtered, so an item can be Band A for the chain and Band C in one district.
- **Sales Mix %**: a band's Net Sales ÷ Net Sales of all bands in the same group.
- **Units Mix %**: the same as Sales Mix %, on Units.
- **Discount Penetration**: Net Sales on lines that carry a discount (`DISCOUNT_AMT > 0`) ÷ Net Sales.
