"""A reproducible commerce snapshot. The query path never opens a user database."""

import sqlite3
from contextlib import closing
from datetime import date, timedelta
from random import Random

SCHEMA = {
    "orders": {
        "id": "INTEGER", "customer_id": "INTEGER", "product_id": "INTEGER",
        "ordered_at": "TEXT", "region": "TEXT", "quantity": "INTEGER",
        "total": "REAL", "status": "TEXT",
    },
    "customers": {"id": "INTEGER", "name": "TEXT", "city": "TEXT"},
    "products": {"id": "INTEGER", "name": "TEXT", "category": "TEXT", "price": "REAL"},
}

PRODUCTS = [
    ("Studio headphones", "Audio", 129.90), ("USB microphone", "Audio", 89.50),
    ("Wireless speaker", "Audio", 75.00), ("Desk lamp", "Workspace", 45.90),
    ("Monitor stand", "Workspace", 59.90), ("Laptop sleeve", "Accessories", 32.00),
    ("Travel hub", "Accessories", 67.50), ("Mechanical keyboard", "Workspace", 119.00),
    ("Camera strap", "Photography", 23.90), ("Tripod", "Photography", 79.90),
]
REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America", "Middle East", "Africa"]


def snapshot() -> bytes:
    rng = Random(73)
    with closing(sqlite3.connect(":memory:")) as db:
        # email is deliberately present in storage and absent from the public schema.
        for table, columns in SCHEMA.items():
            fields = [f"{key} {kind}" for key, kind in columns.items()]
            fields[0] += " PRIMARY KEY"
            if table == "customers":
                fields.append("email TEXT")
            db.execute(f"CREATE TABLE {table} ({', '.join(fields)})")
        db.executemany("INSERT INTO products VALUES (?, ?, ?, ?)",
                       ((i, *item) for i, item in enumerate(PRODUCTS, 1)))
        cities = ["Seattle", "Istanbul", "Paris", "Osaka", "Lagos", "Lima", "Dubai", "Toronto"]
        db.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?)",
            ((i, f"Customer {i:03}", rng.choice(cities), f"user{i}@example.invalid")
             for i in range(1, 121)),
        )
        rows = []
        for i in range(1, 1201):
            product = rng.randrange(len(PRODUCTS))
            qty = rng.randint(1, 5)
            day = date(2025, 1, 1) + timedelta(days=rng.randrange(365))
            region = rng.choices(REGIONS, weights=[31, 24, 19, 12, 8, 6])[0]
            status = rng.choices(["completed", "pending", "cancelled"], [8, 1, 1])[0]
            rows.append((i, rng.randint(1, 120), product + 1, day.isoformat(), region,
                         qty, round(qty * PRODUCTS[product][2], 2), status))
        db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        db.commit()
        return db.serialize()
