"""Add loyalty customers to your own Gold layer for day 6: a customer table, and a customer on about 40% of sales."""

import os

import psycopg

from seed import customer_rows

TABLES = """
DROP TABLE IF EXISTS gold.dim_customer;
CREATE TABLE gold.dim_customer (
    customer_key INTEGER PRIMARY KEY, customer_id TEXT, full_name TEXT, email TEXT, phone TEXT,
    tier TEXT, effective_from DATE, effective_to DATE, is_current BOOLEAN);
ALTER TABLE gold.fact_sales ADD COLUMN IF NOT EXISTS customer_key INTEGER;
"""

# A transaction's hash decides whether it has a customer and which one, so every line of a basket agrees.
ASSIGN = """
UPDATE gold.fact_sales SET customer_key = CASE
    WHEN abs(hashtext(txn_id::text)) %% 10 < 4 THEN (%(keys)s::int[])[1 + abs(hashtext(txn_id::text || 'c')) %% %(n)s]
END
"""


def main() -> None:
    # Required rather than defaulted, so the seeded copy, which already has customers, is never changed by mistake.
    url = os.environ.get("WAREHOUSE_ADMIN_URL")
    if not url:
        raise SystemExit("Set WAREHOUSE_ADMIN_URL to a login that can change your own warehouse, then run this again.")
    customers, current_keys = customer_rows()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(TABLES)
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO gold.dim_customer VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", customers)
            cur.execute(ASSIGN, {"keys": current_keys, "n": len(current_keys)})
            updated = cur.rowcount
    print(f"Added {len(customers)} customer versions and set customer_key on {updated:,} sales lines.")
    print("Grant your read-only role SELECT on gold.dim_customer so the agent can read it.")


if __name__ == "__main__":
    main()
