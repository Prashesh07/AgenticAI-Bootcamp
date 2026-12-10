# Warehouse schema

The retail warehouse in **Snowflake**: the read-only views in database `RETAIL_MEDALLION`, schema
`POWERBI`. They present the Gold layer as a star schema with three dimensions and two fact views.
These views are the only tables you can query. Always use the full name, e.g.
`RETAIL_MEDALLION.POWERBI.FACT_SALES`. Read [rules.md](rules.md) before writing SQL against it.

## How the tables join

```
DIM_DATE  1 ──< FACT_SALES >── 1  DIM_ITEM          DIM_DATE  1 ──< FACT_INVENTORY >── 1  DIM_ITEM
DIM_STORE 1 ──< FACT_SALES                           DIM_STORE 1 ──< FACT_INVENTORY
```

| From | To | On |
|---|---|---|
| `FACT_SALES`, `FACT_INVENTORY` | `DIM_DATE` | `DATE_KEY` |
| `FACT_SALES`, `FACT_INVENTORY` | `DIM_ITEM` | `ITEM_KEY` |
| `FACT_SALES`, `FACT_INVENTORY` | `DIM_STORE` | `STORE_KEY` |

## Facts

### RETAIL_MEDALLION.POWERBI.FACT_SALES
Sales from the point-of-sale system. **One row per transaction line**: one item, in one store, on one
day. Primary key: (`TRANSACTION_ID`, `LINE_ID`).

| Column | Type | Meaning |
|---|---|---|
| `TRANSACTION_ID` | VARCHAR | The basket. One transaction can have several lines |
| `LINE_ID` | NUMBER(10,0) | Line number within the transaction |
| `DATE_KEY` | NUMBER(8,0) | Joins `DIM_DATE.DATE_KEY` (YYYYMMDD): the day of the sale |
| `ITEM_KEY` | NUMBER | Joins `DIM_ITEM.ITEM_KEY` |
| `STORE_KEY` | NUMBER | Joins `DIM_STORE.STORE_KEY` |
| `SALES_QTY` | NUMBER(10,0) | Units sold on the line |
| `UNIT_PRICE` | NUMBER(10,2) | Selling price per unit, before discount |
| `DISCOUNT_AMT` | NUMBER(10,2) | Discount on the line |
| `UNIT_COST` | NUMBER(10,2) | Cost per unit, taken from `DIM_ITEM` |
| `GROSS_SALES` | NUMBER(14,2) | `SALES_QTY` × `UNIT_PRICE` |
| `NET_SALES` | NUMBER(14,2) | `GROSS_SALES` − `DISCOUNT_AMT` |
| `COGS_AMT` | NUMBER(14,2) | Cost of goods sold: `SALES_QTY` × `UNIT_COST` |
| `SALES_DATE` | DATE | The day of the sale as a date (always the same day as `DATE_KEY`) |

### RETAIL_MEDALLION.POWERBI.FACT_INVENTORY
Stock levels. **One row per date, item and store**: a daily snapshot of what was on hand. Primary
key: (`DATE_KEY`, `ITEM_KEY`, `STORE_KEY`).

| Column | Type | Meaning |
|---|---|---|
| `DATE_KEY` | NUMBER(8,0) | Joins `DIM_DATE.DATE_KEY`: the day of the snapshot |
| `ITEM_KEY` | NUMBER | Joins `DIM_ITEM.ITEM_KEY` |
| `STORE_KEY` | NUMBER | Joins `DIM_STORE.STORE_KEY` |
| `ON_HAND_QTY` | NUMBER(10,0) | Units in stock on that day |
| `UNIT_COST` | NUMBER(10,2) | Cost per unit |
| `STOCK_VALUE_AT_COST` | NUMBER(14,2) | `ON_HAND_QTY` × `UNIT_COST` |
| `SNAPSHOT_DATE` | DATE | The day of the snapshot as a date (always the same day as `DATE_KEY`) |

Because each row is a snapshot, stock **can be added across items and stores, but not across days**:
the same units are counted again on every day they sit on the shelf. For a period, take the stock on
one day (usually the last day of the period) or an average of daily totals.

## Dimensions

### RETAIL_MEDALLION.POWERBI.DIM_DATE
The calendar, **one row per day**, seeded from 2024-01-01 to 2027-12-31. Primary key: `DATE_KEY`.
Having a row for a date doesn't mean there were sales on it.

| Column | Type | Meaning |
|---|---|---|
| `DATE_KEY` | NUMBER(8,0) | YYYYMMDD, e.g. 20260915 |
| `FULL_DATE` | DATE | The date |
| `ISO_DATE` | VARCHAR(10) | The date as text, YYYY-MM-DD |
| `CAL_YEAR` | NUMBER(4,0) | Calendar year |
| `CAL_QUARTER` | NUMBER(1,0) | Calendar quarter, 1 to 4 |
| `QUARTER_LABEL` | VARCHAR(2) | `Q1` to `Q4` |
| `CAL_MONTH` | NUMBER(2,0) | Calendar month, 1 to 12 |
| `MONTH_NAME` | VARCHAR | Month name |
| `YEAR_MONTH` | VARCHAR(7) | YYYY-MM |
| `DAY_OF_MONTH` | NUMBER(2,0) | 1 to 31 |
| `DAY_OF_QUARTER` | NUMBER(3,0) | Day number within the quarter, from 1 |
| `ISO_YEAR` | NUMBER(4,0) | The ISO year the day's week belongs to |
| `ISO_WEEK` | NUMBER(2,0) | ISO week number, 1 to 53 |
| `ISO_YEAR_WEEK` | VARCHAR(8) | e.g. `2026-W48` |
| `ISO_DAY_OF_WEEK` | NUMBER(1,0) | 1 = Monday … 7 = Sunday |
| `DAY_NAME` | VARCHAR | Day name |
| `IS_WEEKEND` | BOOLEAN | True on Saturday and Sunday |
| `QUARTER_START_DATE` | DATE | First day of the day's quarter |
| `SAME_DATE_PRIOR_YEAR` | DATE | The same calendar date one year earlier, for year-over-year comparisons |

### RETAIL_MEDALLION.POWERBI.DIM_ITEM
The products, from the item master. Primary key: `ITEM_KEY` (a surrogate number). Business key:
`ITEM_ID`. Hierarchy: `CATEGORY` → subclass → item; `BRAND` sits beside it.

| Column | Type | Meaning |
|---|---|---|
| `ITEM_KEY` | NUMBER | Surrogate key; join facts on this |
| `ITEM_ID` | VARCHAR | The business's item id; never empty |
| `ITEM_NAME` | VARCHAR | Item name |
| `BRAND` | VARCHAR | Brand |
| `CATEGORY` | VARCHAR | Top level of the product hierarchy |
| `SUBCLASS_ID` | VARCHAR | Subclass id |
| `SUBCLASS_NAME` | VARCHAR | Subclass name |
| `UNIT_COST` | NUMBER(10,2) | Current cost per unit |
| `LIST_PRICE` | NUMBER(10,2) | Current list price per unit |
| `UNIT_MARGIN` | NUMBER(10,2) | `LIST_PRICE` − `UNIT_COST` |

### RETAIL_MEDALLION.POWERBI.DIM_STORE
The stores, from the store master. Primary key: `STORE_KEY` (a surrogate number). Business key:
`STORE_ID`. Hierarchy: `REGION` → district → store.

| Column | Type | Meaning |
|---|---|---|
| `STORE_KEY` | NUMBER | Surrogate key; join facts on this |
| `STORE_ID` | VARCHAR | The business's store id; never empty |
| `STORE_NAME` | VARCHAR | Store name |
| `CITY` | VARCHAR | City |
| `DISTRICT_ID` | VARCHAR | District id |
| `DISTRICT_NAME` | VARCHAR | District name |
| `REGION` | VARCHAR | Region |
| `STORE_TYPE` | VARCHAR | Kind of store |
| `OPEN_DATE` | DATE | When the store opened |

## Not in this warehouse

Questions that need any of these can't be answered from the data; say so rather than guess.

- **Customers**: there is no customer table, so nothing about loyalty members or individual shoppers.
- **Channels**: there is no web or online flag; sales are by store only.
- **Item or store history**: there is one row per item and per store, with no versions, so
  questions like "what was this item's category last year" use today's values.
- **Anything beyond sales and stock**: e.g. staff, footfall, budgets or targets, marketing, suppliers.
