import os
from decimal import Decimal

import snowflake.connector

# Claude reads every row it gets back, so a large result would swamp its context.
MAX_ROWS = 100


def connect():
    """Open a Snowflake connection from environment variables."""
    params = {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],  # e.g. "xy12345.ap-southeast-1"
        "user": os.environ["SNOWFLAKE_USER"],
        "password": os.environ["SNOWFLAKE_PASSWORD"],
        "warehouse": os.environ["SNOWFLAKE_WAREHOUSE"],
        "database": os.environ["SNOWFLAKE_DATABASE"],
        "schema": os.environ["SNOWFLAKE_SCHEMA"],
        # Stop runaway queries written by the model.
        "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": 60},
    }
    if os.environ.get("SNOWFLAKE_ROLE"):
        params["role"] = os.environ["SNOWFLAKE_ROLE"]
    return snowflake.connector.connect(**params)


def run(sql: str) -> list[dict]:
    """Run one query and return at most MAX_ROWS rows.

    Raises snowflake.connector.errors.Error (e.g. ProgrammingError) on failure.
    """
    conn = connect()
    try:
        cur = conn.cursor()
        try:
            cur.execute(sql)
            # Snowflake returns unquoted column names in UPPERCASE; lowercase them
            # so they match what Claude wrote (e.g. net_sales, margin_pct).
            columns = [c[0].lower() for c in cur.description]
            return [dict(zip(columns, map(plain, row))) for row in cur.fetchmany(MAX_ROWS)]
        finally:
            cur.close()
    finally:
        conn.close()


def plain(value):
    """Turn a database value into one JSON can carry."""
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value