"""Built-in sample SQLite database for local exploration, demos, and tests."""

from __future__ import annotations

import sqlite3

from pg_mcp_guard.backends import SQLiteBackend


def create_demo_connection() -> sqlite3.Connection:
    """Create an in-memory SQLite database seeded with realistic schema and PII columns."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;

        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT NOT NULL,
            ssn TEXT NOT NULL,
            plan_tier TEXT NOT NULL DEFAULT 'starter',
            created_at TEXT NOT NULL
        );

        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price_cents INTEGER NOT NULL
        );

        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL,
            total_cents INTEGER NOT NULL,
            status TEXT NOT NULL,
            ordered_at TEXT NOT NULL
        );

        CREATE INDEX idx_orders_customer_id ON orders(customer_id);
        CREATE INDEX idx_orders_status ON orders(status);

        INSERT INTO customers (
            id, full_name, email, phone, ssn, plan_tier, created_at
        ) VALUES
            (
                1, 'Alice Mercer', 'alice.mercer@example.com', '+1-415-555-0192',
                '123-45-6789', 'enterprise', '2026-01-10T09:15:00Z'
            ),
            (
                2, 'Brian Chen', 'brian.chen@acme.io', '+1-212-555-0148',
                '987-65-4321', 'pro', '2026-02-04T14:30:00Z'
            ),
            (
                3, 'Carla Diaz', 'carla.diaz@northstar.org', '+1-312-555-0175',
                '555-12-3456', 'starter', '2026-03-19T11:00:00Z'
            );

        INSERT INTO products (id, sku, name, category, price_cents) VALUES
            (10, 'PG-GUARD-01', 'Query Firewall Seat', 'security', 4900),
            (20, 'PG-AUDIT-02', 'Audit Trail Add-on', 'compliance', 9900),
            (30, 'PG-PLAN-03', 'Plan Inspector Pack', 'observability', 2900);

        INSERT INTO orders (
            id, customer_id, product_id, quantity, total_cents, status, ordered_at
        ) VALUES
            (100, 1, 10, 5, 24500, 'paid', '2026-04-01T10:00:00Z'),
            (101, 1, 20, 1, 9900, 'paid', '2026-04-02T16:20:00Z'),
            (102, 2, 10, 2, 9800, 'pending', '2026-04-05T08:45:00Z'),
            (103, 3, 30, 1, 2900, 'paid', '2026-04-06T12:10:00Z');
        """
    )
    conn.execute("PRAGMA query_only = ON")
    return conn


def create_demo_backend() -> SQLiteBackend:
    """Return a ready-to-use read-only SQLiteBackend backed by the demo database."""
    return SQLiteBackend(connection=create_demo_connection())
