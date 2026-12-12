"""
support_tool/db.py: SQLite storage, indexing, search, flag computation, and
suggested-reply generation for Daily Brew's internal support tool.
"""

import csv
from datetime import datetime
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "support.db"
ORDERS_CSV = BASE_DIR / "orders.csv"
TICKETS_CSV = BASE_DIR / "tickets.csv"

# Default reference timestamp matches the generated dataset window (2026-12-11)
DEFAULT_REFERENCE_TIME = datetime(2026, 12, 11, 18, 0, 0)


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or DEFAULT_DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[Path] = None, force_reseed: bool = False) -> None:
    target_path = db_path or DEFAULT_DB_PATH
    if force_reseed and target_path.exists():
        target_path.unlink()

    conn = get_connection(target_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                customer_phone TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                courier TEXT,
                awb TEXT,
                pincode TEXT NOT NULL,
                items TEXT NOT NULL,
                total INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                customer_phone TEXT NOT NULL,
                created_at TEXT NOT NULL,
                channel TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL,
                reply_text TEXT,
                replied_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_orders_phone_created
                ON orders(customer_phone, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_orders_awb
                ON orders(awb);
            CREATE INDEX IF NOT EXISTS idx_orders_status_created
                ON orders(status, created_at);
            CREATE INDEX IF NOT EXISTS idx_tickets_phone_status
                ON tickets(customer_phone, status);
            """
        )

        order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        if order_count == 0:
            if not ORDERS_CSV.exists() or not TICKETS_CSV.exists():
                from support_tool.seed_data import generate_datasets
                generate_datasets()

            with ORDERS_CSV.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = [
                    (
                        r["order_id"].strip().upper(),
                        r["customer_phone"].strip(),
                        r["customer_name"].strip(),
                        r["created_at"].strip(),
                        r["status"].strip().lower(),
                        (r["courier"] or "").strip(),
                        (r["awb"] or "").strip().upper(),
                        r["pincode"].strip(),
                        r["items"].strip(),
                        int(r["total"]),
                    )
                    for r in reader
                ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO orders
                (order_id, customer_phone, customer_name, created_at, status, courier, awb, pincode, items, total)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

        ticket_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        if ticket_count == 0 and TICKETS_CSV.exists():
            with TICKETS_CSV.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                t_rows = [
                    (
                        r["ticket_id"].strip(),
                        r["customer_phone"].strip(),
                        r["created_at"].strip(),
                        r["channel"].strip().lower(),
                        r["message"].strip(),
                        r["status"].strip().lower(),
                    )
                    for r in reader
                ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO tickets
                (ticket_id, customer_phone, created_at, channel, message, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                t_rows,
            )

        conn.commit()
    finally:
        conn.close()


def is_delayed_shipped_order(
    status: str,
    created_at: str,
    ref_time: Optional[datetime] = None,
) -> Dict[str, Any]:
    ref = ref_time or DEFAULT_REFERENCE_TIME
    order_dt = datetime.fromisoformat(created_at)
    age_days = round((ref - order_dt).total_seconds() / 86400.0, 1)
    delayed = status.lower() == "shipped" and age_days > 7.0
    return {"delayed_over_7d": delayed, "age_days": age_days}


def build_suggested_reply(order: Optional[Dict[str, Any]], customer_name: str = "there") -> str:
    if not order:
        return (
            f"Hi {customer_name}, thanks for reaching out to Daily Brew! "
            "Could you please share your order ID (e.g., DB10231) so we can check your shipment right away?"
        )

    oid = order["order_id"]
    status = order["status"].lower()
    courier = order.get("courier") or "our courier partner"
    awb = order.get("awb") or "pending assignment"
    items = order.get("items") or "your coffee order"

    if status == "packed":
        return (
            f"Hi {order['customer_name']}, your Daily Brew order {oid} ({items}) is packed and ready for pickup! "
            "It will ship within 1–2 business days, and we'll share your tracking AWB as soon as the courier scans it."
        )
    if status == "shipped":
        if order.get("delayed_over_7d"):
            return (
                f"Hi {order['customer_name']}, we're really sorry for the delay on order {oid} ({items}). "
                f"It shipped via {courier} (AWB: {awb}) and has been in transit longer than expected. "
                "I'm escalating this with our courier escalation desk right now for a priority delivery update within 24 hours."
            )
        return (
            f"Hi {order['customer_name']}, your Daily Brew order {oid} ({items}) has shipped via {courier} "
            f"(AWB: {awb}). Delivery typically takes 3–7 business days depending on your pin code."
        )
    if status == "delivered":
        return (
            f"Hi {order['customer_name']}, our records show order {oid} ({items}) was delivered via {courier} "
            f"(AWB: {awb}). If you didn't receive it or if any bottle arrived damaged/leaking, please reply with a quick note or photo and we'll fix it right away!"
        )
    if status == "returned":
        return (
            f"Hi {order['customer_name']}, we see your order {oid} ({items}) via {courier} (AWB: {awb}) was marked as returned/RTO. "
            "Would you prefer a full refund (processed in 5–7 business days; please share your UPI ID if COD) or a free re-shipment to your address?"
        )
    return (
        f"Hi {order['customer_name']}, we're checking on your Daily Brew order {oid} ({items}) "
        "and will get back to you shortly."
    )


def _enrich_order(row: sqlite3.Row, ref_time: Optional[datetime] = None) -> Dict[str, Any]:
    d = dict(row)
    d.update(is_delayed_shipped_order(d["status"], d["created_at"], ref_time=ref_time))
    return d


def search_customer_orders(
    query: str,
    db_path: Optional[Path] = None,
    ref_time: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Search by customer_phone, order_id, or AWB.
    Resolves the matching customer(s) and returns ALL of their orders newest first.
    """
    t0 = time.perf_counter()
    q = query.strip()
    if not q:
        return {"query": query, "customers": [], "elapsed_ms": 0.0}

    q_upper = q.upper()
    conn = get_connection(db_path)
    try:
        matched_rows = conn.execute(
            """
            SELECT DISTINCT customer_phone, order_id
            FROM orders
            WHERE customer_phone = ?
               OR order_id = ?
               OR awb = ?
            """,
            (q, q_upper, q_upper),
        ).fetchall()

        if not matched_rows:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
            return {"query": query, "customers": [], "elapsed_ms": elapsed_ms}

        phones = []
        matched_order_ids = set()
        for r in matched_rows:
            if r["customer_phone"] not in phones:
                phones.append(r["customer_phone"])
            matched_order_ids.add(r["order_id"])

        customers_out: List[Dict[str, Any]] = []
        for phone in phones:
            order_rows = conn.execute(
                """
                SELECT * FROM orders
                WHERE customer_phone = ?
                ORDER BY created_at DESC
                """,
                (phone,),
            ).fetchall()
            orders = [_enrich_order(o, ref_time=ref_time) for o in order_rows]
            for o in orders:
                o["matched"] = o["order_id"] in matched_order_ids

            open_tickets = conn.execute(
                "SELECT COUNT(*) FROM tickets WHERE customer_phone = ? AND status = 'open'",
                (phone,),
            ).fetchone()[0]

            customers_out.append({
                "customer_phone": phone,
                "customer_name": orders[0]["customer_name"] if orders else "Unknown",
                "total_orders": len(orders),
                "open_ticket_count": open_tickets,
                "multi_open_tickets": open_tickets > 1,
                "has_delayed_order": any(o["delayed_over_7d"] for o in orders),
                "orders": orders,
            })

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
        return {"query": query, "customers": customers_out, "elapsed_ms": elapsed_ms}
    finally:
        conn.close()


def get_open_tickets(
    db_path: Optional[Path] = None,
    ref_time: Optional[datetime] = None,
    include_resolved: bool = False,
) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        where_clause = "" if include_resolved else "WHERE t.status = 'open'"
        rows = conn.execute(
            f"""
            SELECT t.*,
                   (SELECT COUNT(*) FROM tickets t2
                    WHERE t2.customer_phone = t.customer_phone AND t2.status = 'open') AS open_ticket_count
            FROM tickets t
            {where_clause}
            ORDER BY t.created_at DESC
            """
        ).fetchall()

        results: List[Dict[str, Any]] = []
        for r in rows:
            ticket = dict(r)
            phone = ticket["customer_phone"]
            order_rows = conn.execute(
                """
                SELECT * FROM orders
                WHERE customer_phone = ?
                ORDER BY created_at DESC
                """,
                (phone,),
            ).fetchall()
            orders = [_enrich_order(o, ref_time=ref_time) for o in order_rows]
            latest_order = orders[0] if orders else None
            customer_name = latest_order["customer_name"] if latest_order else "Customer"

            ticket["customer_name"] = customer_name
            ticket["latest_order"] = latest_order
            ticket["all_orders_count"] = len(orders)
            ticket["has_delayed_order"] = any(o["delayed_over_7d"] for o in orders)
            ticket["multi_open_tickets"] = ticket["open_ticket_count"] > 1
            ticket["suggested_reply"] = build_suggested_reply(latest_order, customer_name=customer_name)
            results.append(ticket)

        return results
    finally:
        conn.close()


def send_ticket_reply(
    ticket_id: str,
    reply_text: str,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        existing = conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        if not existing:
            return None

        now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        conn.execute(
            """
            UPDATE tickets
            SET status = 'resolved', reply_text = ?, replied_at = ?
            WHERE ticket_id = ?
            """,
            (reply_text.strip(), now_iso, ticket_id),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        return dict(updated)
    finally:
        conn.close()


def get_stats(
    db_path: Optional[Path] = None,
    ref_time: Optional[datetime] = None,
) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        total_tickets = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        open_tickets = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'open'"
        ).fetchone()[0]
        multi_ticket_customers = conn.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT customer_phone FROM tickets
                WHERE status = 'open'
                GROUP BY customer_phone
                HAVING COUNT(*) > 1
            )
            """
        ).fetchone()[0]

        shipped_rows = conn.execute(
            "SELECT created_at FROM orders WHERE status = 'shipped'"
        ).fetchall()
        delayed_shipped = sum(
            1
            for r in shipped_rows
            if is_delayed_shipped_order("shipped", r["created_at"], ref_time=ref_time)[
                "delayed_over_7d"
            ]
        )

        return {
            "total_orders": total_orders,
            "total_tickets": total_tickets,
            "open_tickets": open_tickets,
            "delayed_shipped_orders": delayed_shipped,
            "multi_ticket_customers": multi_ticket_customers,
        }
    finally:
        conn.close()
