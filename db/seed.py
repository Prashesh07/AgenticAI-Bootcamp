"""Build the seeded copy of the bootcamp's Gold layer, with the dataset overview's traps built in."""

import datetime as dt
import io
import os
import random
import sys

import psycopg

ADMIN_URL = os.environ.get("WAREHOUSE_ADMIN_URL", "postgresql://postgres:bootcamp@localhost:5544/warehouse")
START, END = dt.date(2025, 1, 1), dt.date(2026, 11, 2)
LOADED_AT = dt.datetime(2026, 11, 3, 2, 0)
rng = random.Random(42)

SCHEMA = """
DROP SCHEMA IF EXISTS gold CASCADE;
DROP SCHEMA IF EXISTS etl CASCADE;
CREATE SCHEMA gold;
CREATE SCHEMA etl;

CREATE TABLE gold.dim_date (
    date_key INTEGER PRIMARY KEY, calendar_date DATE, day_of_week TEXT, iso_week INTEGER,
    iso_year INTEGER, month INTEGER, quarter INTEGER, year INTEGER, weekend_flag BOOLEAN);
CREATE TABLE gold.dim_item (
    item_key INTEGER PRIMARY KEY, item_id TEXT, item_description TEXT, department TEXT,
    class TEXT, subclass TEXT, size TEXT, colour TEXT,
    effective_from DATE, effective_to DATE, is_current BOOLEAN);
CREATE TABLE gold.dim_location (
    location_key INTEGER PRIMARY KEY, location_id TEXT, location_name TEXT, location_type TEXT,
    district TEXT, region TEXT, effective_from DATE, effective_to DATE, is_current BOOLEAN);
CREATE TABLE gold.dim_customer (
    customer_key INTEGER PRIMARY KEY, customer_id TEXT, full_name TEXT, email TEXT, phone TEXT,
    tier TEXT, effective_from DATE, effective_to DATE, is_current BOOLEAN);
CREATE TABLE gold.fact_sales (
    date_key INTEGER, item_key INTEGER, location_key INTEGER, customer_key INTEGER,
    txn_id TEXT, txn_line_no INTEGER, units INTEGER,
    gross_sales_amount NUMERIC(12, 2), discount_amount NUMERIC(12, 2), net_sales_amount NUMERIC(12, 2));
CREATE TABLE etl.load_runs (
    run_id SERIAL PRIMARY KEY, table_name TEXT, loaded_at TIMESTAMP, rows_loaded INTEGER, status TEXT);
"""

INDEXES = """
CREATE INDEX ON gold.fact_sales (date_key);
CREATE INDEX ON gold.fact_sales (item_key);
CREATE INDEX ON gold.fact_sales (location_key);
"""

READ_ONLY_ROLE = """
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_ro') THEN
        CREATE ROLE agent_ro LOGIN PASSWORD 'agent_ro';
    END IF;
END $$;
GRANT USAGE ON SCHEMA gold, etl TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA gold TO agent_ro;
GRANT SELECT ON etl.load_runs TO agent_ro;
"""

STORES = [
    # location_id, name, type, district, region, daily transactions
    ("L01", "Thamel", "Store", "Kathmandu", "Central", 46),
    ("L02", "New Road", "Store", "Kathmandu", "Central", 52),
    ("L03", "Lazimpat", "Store", "Kathmandu", "Central", 30),
    ("L04", "Patan Durbar", "Store", "Lalitpur", "Central", 34),
    ("L05", "Jawalakhel", "Store", "Lalitpur", "Central", 28),
    ("L06", "Biratnagar Main", "Store", "Biratnagar", "East", 32),
    ("L07", "Dharan Bazaar", "Store", "Dharan", "East", 22),
    ("L08", "Lakeside", "Store", "Pokhara", "West", 36),
    ("L09", "Mahendrapul", "Store", "Pokhara", "West", 24),
    ("L10", "Traffic Chowk", "Store", "Butwal", "West", 20),
    ("L11", "Web Store", "Web", "Kathmandu", "Central", 70),
]
JAWALAKHEL_MOVE = dt.date(2026, 4, 1)

DEPARTMENTS = {
    "Menswear": {"Shirts": ["Formal", "Casual"], "Trousers": ["Chinos", "Jeans"], "Outerwear": ["Jackets", "Hoodies"]},
    "Womenswear": {"Dresses": ["Day", "Evening"], "Tops": ["Blouses", "T-shirts"], "Kurta": ["Cotton", "Silk"]},
    "Kids": {"Boys": ["Tops", "Bottoms"], "Girls": ["Tops", "Dresses"]},
    "Footwear": {"Sneakers": ["Running", "Casual"], "Sandals": ["Flat", "Heeled"]},
    "Accessories": {"Bags": ["Backpacks", "Handbags"], "Scarves": ["Pashmina", "Cotton"]},
}
COLOURS = ["Black", "White", "Navy", "Maroon", "Olive", "Mustard", "Grey"]
CLOTH_SIZES, SHOE_SIZES = ["S", "M", "L", "XL"], ["39", "40", "41", "42", "43"]
FIRST = ["Aarav", "Sita", "Bikash", "Anjali", "Rohan", "Pooja", "Suman", "Nisha", "Prakash", "Sarita",
         "Kiran", "Asmita", "Dipesh", "Rina", "Sagar", "Manisha", "Bishal", "Kabita", "Nabin", "Sunita"]
LAST = ["Shrestha", "Gurung", "Tamang", "Rai", "Thapa", "Maharjan", "Karki", "Adhikari", "Joshi", "Basnet"]


def date_rows():
    rows, day = [], START
    while day <= END:
        iso_year, iso_week, _ = day.isocalendar()
        rows.append((int(day.strftime("%Y%m%d")), day, day.strftime("%A"), iso_week, iso_year,
                     day.month, (day.month - 1) // 3 + 1, day.year, day.weekday() >= 5))
        day += dt.timedelta(days=1)
    return rows


def item_rows():
    """Make about 150 items; some are reclassed or renamed, which adds a second version."""
    rows, prices, key = [], {}, 0
    for dept, classes in DEPARTMENTS.items():
        for cls, subclasses in classes.items():
            for sub in subclasses:
                for n in range(rng.randint(5, 8)):
                    key += 1
                    item_id = f"I{key:04d}"
                    size = rng.choice(SHOE_SIZES if dept == "Footwear" else CLOTH_SIZES)
                    colour = rng.choice(COLOURS)
                    desc = f"{colour} {sub} {cls[:-1] if cls.endswith('s') else cls} {n + 1}"
                    prices[item_id] = rng.choice([799, 999, 1299, 1599, 1999, 2499, 3499, 4999])
                    rows.append([item_id, desc, dept, cls, sub, size, colour])
    items, versions = [], {}
    item_key = 0
    for item_id, desc, dept, cls, sub, size, colour in rows:
        changes = None
        if rng.random() < 0.06:
            other = rng.choice([c for c in DEPARTMENTS[dept] if c != cls])
            changes = (dt.date(2026, 1, 1), desc, other, rng.choice(DEPARTMENTS[dept][other]))
        elif rng.random() < 0.04:
            changes = (dt.date(2025, 9, 1), desc.replace(" 1", " Classic 1"), cls, sub)
        item_key += 1
        end = changes[0] - dt.timedelta(days=1) if changes else None
        items.append((item_key, item_id, desc, dept, cls, sub, size, colour, START, end, changes is None))
        versions[item_id] = [(item_key, START, end)]
        if changes:
            item_key += 1
            start, new_desc, new_cls, new_sub = changes
            items.append((item_key, item_id, new_desc, dept, new_cls, new_sub, size, colour, start, None, True))
            versions[item_id].append((item_key, start, None))
    return items, versions, prices


def location_rows():
    rows, versions = [], {}
    key = 0
    for loc_id, name, kind, district, region, _ in STORES:
        key += 1
        if loc_id == "L05":
            end = JAWALAKHEL_MOVE - dt.timedelta(days=1)
            rows.append((key, loc_id, name, kind, district, region, START, end, False))
            versions[loc_id] = [(key, START, end)]
            key += 1
            rows.append((key, loc_id, name, kind, "Kathmandu", region, JAWALAKHEL_MOVE, None, True))
            versions[loc_id].append((key, JAWALAKHEL_MOVE, None))
        else:
            rows.append((key, loc_id, name, kind, district, region, START, None, True))
            versions[loc_id] = [(key, START, None)]
    return rows, versions


def customer_rows():
    """Make 400 loyalty customers; some are promoted from Silver to Gold during 2026."""
    rows, current_keys, key = [], [], 0
    for n in range(1, 401):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        name, email = f"{first} {last}", f"{first.lower()}.{last.lower()}{n}@example.com"
        phone = f"98{rng.randint(10_000_000, 99_999_999)}"
        cust_id = f"C{n:04d}"
        key += 1
        if rng.random() < 0.15:
            promoted = dt.date(2026, rng.randint(2, 9), 1)
            rows.append((key, cust_id, name, email, phone, "Silver", START, promoted - dt.timedelta(days=1), False))
            key += 1
            rows.append((key, cust_id, name, email, phone, "Gold", promoted, None, True))
        else:
            rows.append((key, cust_id, name, email, phone, rng.choice(["Silver", "Silver", "Gold"]), START, None, True))
        current_keys.append(key)
    return rows, current_keys


def version_on(versions: list[tuple], day: dt.date) -> int:
    for key, start, end in versions:
        if start <= day and (end is None or day <= end):
            return key
    return versions[-1][0]


def seasonal(day: dt.date) -> float:
    """Dashain and Tihar lift October and November; 2026 trades about 6 percent above 2025."""
    lift = {10: 1.45, 11: 1.3, 12: 1.1, 4: 1.1}.get(day.month, 1.0)
    weekend = 1.15 if day.weekday() >= 5 else 1.0
    growth = 1.06 if day.year == 2026 else 1.0
    return lift * weekend * growth


def fact_rows(item_versions, prices, location_versions, customer_keys):
    out = io.StringIO()
    item_ids = list(item_versions)
    weights = [rng.uniform(0.2, 3.0) for _ in item_ids]
    txn_no, count, day = 0, 0, START
    while day <= END:
        date_key = int(day.strftime("%Y%m%d"))
        for loc_id, *_rest, daily in STORES:
            loc_key = version_on(location_versions[loc_id], day)
            for _ in range(max(1, int(rng.gauss(daily * seasonal(day), daily * 0.15)))):
                txn_no += 1
                txn_id = f"T{txn_no:07d}"
                customer = rng.choice(customer_keys) if rng.random() < 0.4 else None
                for line in range(1, rng.choice([1, 1, 1, 2, 2, 3, 4]) + 1):
                    item_id = rng.choices(item_ids, weights)[0]
                    units = rng.choice([1, 1, 1, 2, 3])
                    if rng.random() < 0.03:
                        units = -units
                    gross = round(prices[item_id] * units, 2)
                    discount = round(gross * rng.choice([0.1, 0.15, 0.2, 0.3]), 2) if rng.random() < 0.25 else 0.0
                    net = round(gross - discount, 2)
                    if rng.random() < 0.001:
                        net = round(net + rng.choice([-50, 25, 100]), 2)
                    key = version_on(item_versions[item_id], day)
                    out.write(f"{date_key}\t{key}\t{loc_key}\t{customer if customer else '\\N'}\t{txn_id}\t{line}\t"
                              f"{units}\t{gross:.2f}\t{discount:.2f}\t{net:.2f}\n")
                    count += 1
        day += dt.timedelta(days=1)
    out.seek(0)
    return out, count


def main() -> None:
    items, item_versions, prices = item_rows()
    locations, location_versions = location_rows()
    customers, customer_keys = customer_rows()
    facts, fact_count = fact_rows(item_versions, prices, location_versions, customer_keys)
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(SCHEMA)
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO gold.dim_date VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", date_rows())
            cur.executemany("INSERT INTO gold.dim_item VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", items)
            cur.executemany("INSERT INTO gold.dim_location VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", locations)
            cur.executemany("INSERT INTO gold.dim_customer VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", customers)
            with cur.copy("COPY gold.fact_sales FROM STDIN") as copy:
                while chunk := facts.read(1 << 20):
                    copy.write(chunk)
            cur.executemany(
                "INSERT INTO etl.load_runs (table_name, loaded_at, rows_loaded, status) VALUES (%s,%s,%s,'success')",
                [("gold.fact_sales", LOADED_AT, fact_count), ("gold.dim_item", LOADED_AT, len(items))],
            )
        conn.execute(INDEXES)
        conn.execute(READ_ONLY_ROLE)
    print(f"Seeded {fact_count:,} sales lines, {len(items)} item versions, {len(customers)} customer versions.")


def already_seeded() -> bool:
    with psycopg.connect(ADMIN_URL) as conn:
        found = conn.execute("SELECT to_regclass('gold.fact_sales') IS NOT NULL").fetchone()[0]
        return found and conn.execute("SELECT EXISTS (SELECT 1 FROM gold.fact_sales)").fetchone()[0]


if __name__ == "__main__":
    if "--if-empty" in sys.argv and already_seeded():
        print("The warehouse is already seeded.")
    else:
        main()
