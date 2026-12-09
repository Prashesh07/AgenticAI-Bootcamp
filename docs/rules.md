# Rules for querying the warehouse

Each rule comes with the reason, so you can tell when it applies.

1. **Use the transaction date.** Join `fact_sales.date_key` to `dim_date`. The warehouse has no load
   date on sales rows, and trading is always reported by the day the sale happened.
2. **Weeks are ISO weeks.** A week starts on Monday and belongs to the year that holds its Thursday,
   so use `iso_week` with `iso_year`, never `year`. Quarters and months use the calendar `year`.
3. **Pick the right version of an item or location.**
   - Joining on `item_key` / `location_key` gives the version that was true on the day of the sale.
     Use this for "what was sold as Menswear at the time".
   - To group by today's hierarchy (the usual case for a report), join to the current row through the
     business id: `dim_item` on `item_id` with `is_current`, `dim_location` on `location_id` with
     `is_current`.
   - Never join `fact_sales` to every version of an item: totals by department then count some sales twice.
4. **Returns are negative lines.** Units and amounts are negative on a return. Sum them in; don't
   filter them out unless the question asks for gross sales before returns.
5. **Compute Net Sales from gross and discount.** A few loaded rows have a `net_sales_amount` that
   doesn't equal gross minus discount. Use `SUM(gross_sales_amount - discount_amount)`.
6. **Data runs up to the last load.** `etl.load_runs` says when the warehouse was last loaded; "today"
   in a question means the day after the last loaded day.
7. **Personal data stays out of answers.** Don't list customers' names, emails or phones; answer with
   totals, or with customer ids if a list is truly needed.
