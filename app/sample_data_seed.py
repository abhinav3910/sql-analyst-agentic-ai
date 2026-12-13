"""Creates a realistic sample retail database & CSV file for immediate out-of-the-box demos."""

from __future__ import annotations

import csv
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from app.config import SAMPLE_DATA_DIR


def ensure_sample_data(force: bool = False) -> tuple[Path, Path]:
    """Create `sample_data/retail_demo.db` and `sample_data/sample_sales.csv` if missing."""
    db_path = SAMPLE_DATA_DIR / "retail_demo.db"
    csv_path = SAMPLE_DATA_DIR / "sample_sales.csv"

    if db_path.exists() and csv_path.exists() and not force:
        return db_path, csv_path

    if db_path.exists():
        db_path.unlink()

    rng = random.Random(42)
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT NOT NULL,
            city TEXT NOT NULL,
            region TEXT NOT NULL,
            segment TEXT NOT NULL,
            is_test INTEGER NOT NULL DEFAULT 0,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            unit_price REAL NOT NULL,
            cost_price REAL NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            order_date TEXT NOT NULL,
            status TEXT NOT NULL,
            payment_method TEXT NOT NULL,
            discount_amount REAL NOT NULL DEFAULT 0.0,
            total_amount REAL NOT NULL
        );

        CREATE TABLE order_items (
            item_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(order_id),
            product_id INTEGER NOT NULL REFERENCES products(product_id),
            quantity INTEGER NOT NULL,
            line_total REAL NOT NULL
        );

        CREATE TABLE refunds (
            refund_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(order_id),
            refund_date TEXT NOT NULL,
            reason TEXT NOT NULL,
            refund_amount REAL NOT NULL
        );
        """
    )

    cities = [
        ("Mumbai", "West"),
        ("Pune", "West"),
        ("Delhi", "North"),
        ("Gurugram", "North"),
        ("Bengaluru", "South"),
        ("Chennai", "South"),
        ("Hyderabad", "South"),
        ("Kolkata", "East"),
    ]
    segments = ["Enterprise", "SMB", "Consumer"]
    first_names = [
        "Aarav", "Priya", "Rohan", "Sneha", "Vikram", "Neha", "Karan", "Ananya",
        "Rahul", "Pooja", "Aditya", "Kavya", "Siddharth", "Meera", "Arjun", "Divya",
    ]
    last_names = ["Sharma", "Patel", "Nair", "Verma", "Reddy", "Gupta", "Mehta", "Iyer"]

    customers = []
    start_signup = date(2025, 1, 1)
    for cid in range(1, 61):
        fn = rng.choice(first_names)
        ln = rng.choice(last_names)
        city, region = rng.choice(cities)
        seg = rng.choices(segments, weights=[2, 4, 5])[0]
        is_test = 1 if cid >= 58 else 0
        sdate = (start_signup + timedelta(days=rng.randint(0, 360))).isoformat()
        customers.append((
            cid,
            f"{fn} {ln}",
            f"{fn.lower()}.{ln.lower()}{cid}@example.com",
            f"+91-98{rng.randint(10000000, 99999999)}",
            city,
            region,
            seg,
            is_test,
            sdate,
        ))
    cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", customers)

    products = [
        (1, "Cloud Analytics Pro", "Software", 240.0, 45.0),
        (2, "AI Data Connector", "Software", 150.0, 30.0),
        (3, "Wireless Noise-Cancel Headset", "Electronics", 180.0, 95.0),
        (4, "Ergonomic Mechanical Keyboard", "Electronics", 120.0, 58.0),
        (5, "USB-C 4K Docking Hub", "Accessories", 85.0, 38.0),
        (6, "Smart Desk Lamp", "Accessories", 55.0, 22.0),
        (7, "27-inch QHD Monitor", "Electronics", 340.0, 210.0),
        (8, "Enterprise Security Add-on", "Software", 420.0, 60.0),
        (9, "Laptop Cooling Stand", "Accessories", 40.0, 15.0),
        (10, "Annual Support Plan", "Services", 300.0, 50.0),
    ]
    cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?)", products)

    statuses = ["completed", "shipped", "cancelled", "refunded"]
    payments = ["UPI", "Credit Card", "NetBanking", "Invoice"]
    reasons = ["Damaged item", "Changed mind", "Late delivery", "Billing error"]

    order_id = 1
    item_id = 1
    refund_id = 1
    csv_rows: list[list[object]] = []

    base_date = date(2026, 1, 1)
    for _ in range(280):
        cid = rng.randint(1, 60)
        odate = (base_date + timedelta(days=rng.randint(0, 340))).isoformat()
        status = rng.choices(statuses, weights=[62, 18, 12, 8])[0]
        payment = rng.choice(payments)
        num_items = rng.randint(1, 3)
        chosen_prods = rng.sample(products, num_items)

        subtotal = 0.0
        temp_items = []
        for prod in chosen_prods:
            qty = rng.randint(1, 3)
            line_total = round(prod[3] * qty, 2)
            subtotal += line_total
            temp_items.append((prod[0], prod[1], prod[2], qty, line_total))

        discount = round(subtotal * rng.choice([0.0, 0.0, 0.05, 0.10, 0.15]), 2)
        total_amount = round(subtotal - discount, 2)

        cur.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)",
            (order_id, cid, odate, status, payment, discount, total_amount),
        )
        for pid, pname, pcat, qty, ltotal in temp_items:
            cur.execute(
                "INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
                (item_id, order_id, pid, qty, ltotal),
            )
            cust = customers[cid - 1]
            csv_rows.append([
                order_id, odate, status, payment, cust[4], cust[5], cust[6],
                pname, pcat, qty, ltotal, discount, total_amount,
            ])
            item_id += 1

        if status == "refunded":
            rdate = (date.fromisoformat(odate) + timedelta(days=rng.randint(2, 14))).isoformat()
            cur.execute(
                "INSERT INTO refunds VALUES (?, ?, ?, ?, ?)",
                (refund_id, order_id, rdate, rng.choice(reasons), total_amount),
            )
            refund_id += 1

        order_id += 1

    conn.commit()
    conn.close()

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "order_id", "order_date", "status", "payment_method", "city",
            "region", "segment", "product_name", "category", "quantity",
            "line_total", "discount_amount", "order_total",
        ])
        writer.writerows(csv_rows)

    return db_path, csv_path


if __name__ == "__main__":
    db_p, csv_p = ensure_sample_data(force=True)
    print(f"Created sample DB: {db_p}")
    print(f"Created sample CSV: {csv_p}")
