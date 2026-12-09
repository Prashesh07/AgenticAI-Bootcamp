# Warehouse schema

The Gold layer of the retail warehouse, in the `gold` schema of Postgres. One fact table and four
dimensions in a star. Read [rules.md](rules.md) before writing SQL against it.

## gold.fact_sales
One row per transaction line: one item, at one location, on one day.

| Column | Meaning |
|---|---|
| `date_key` | Joins `dim_date.date_key` (YYYYMMDD) |
| `item_key` | Joins `dim_item.item_key`: the item version on the day of the sale |
| `location_key` | Joins `dim_location.location_key`: the location version on the day of the sale |
| `customer_key` | Joins `dim_customer.customer_key`; empty when the shopper isn't a loyalty member |
| `txn_id` | The basket. One transaction can have several lines |
| `txn_line_no` | Line number within the transaction |
| `units` | Units sold; negative on a return |
| `gross_sales_amount` | Price × units, before discount; negative on a return |
| `discount_amount` | Discount on the line; negative on a return |
| `net_sales_amount` | Gross minus discount, as loaded; see rules.md |

## gold.dim_date
One row per calendar day.
`date_key`, `calendar_date`, `day_of_week`, `iso_week`, `iso_year`, `month`, `quarter`, `year`, `weekend_flag`.

## gold.dim_item
One row per item **version**. Hierarchy: `department` → `class` → `subclass` → item. `size` and
`colour` sit on the item, outside the hierarchy.
`item_key` (surrogate), `item_id` (the business item), `item_description`, `department`, `class`,
`subclass`, `size`, `colour`, `effective_from`, `effective_to`, `is_current`.

## gold.dim_location
One row per location **version**. Hierarchy: `region` → `district` → location. `location_type` is
`Store` or `Web`; the web store belongs to a district like any other location.
`location_key` (surrogate), `location_id`, `location_name`, `location_type`, `district`, `region`,
`effective_from`, `effective_to`, `is_current`.

## gold.dim_customer
One row per loyalty customer **version**; `tier` is `Silver` or `Gold`.
`customer_key` (surrogate), `customer_id`, `full_name`, `email`, `phone`, `tier`, `effective_from`,
`effective_to`, `is_current`. Names, emails and phone numbers are personal data.

## etl.load_runs
One row per warehouse load: `table_name`, `loaded_at`, `rows_loaded`, `status`.
