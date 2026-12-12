"""
support_tool/seed_data.py: Deterministically grows the 4 sample orders and 2 sample
tickets into ~1,000 realistic Daily Brew orders (orders.csv) and 80 tickets (tickets.csv).
"""

import csv
from datetime import datetime, timedelta
from pathlib import Path
import random

BASE_DIR = Path(__file__).resolve().parent
ORDERS_CSV = BASE_DIR / "orders.csv"
TICKETS_CSV = BASE_DIR / "tickets.csv"

SEED_ORDERS = [
    ["DB10231", "9876500011", "Asha R", "2026-11-20T10:12:00", "shipped", "Delhivery", "DL883201", "560034", "Cold Brew 6-pack x1", 540],
    ["DB10232", "9876500022", "Rohit K", "2026-11-21T14:40:00", "delivered", "BlueDart", "BD772110", "400050", "Beans 250g x2", 798],
    ["DB10233", "9876500011", "Asha R", "2026-11-25T09:05:00", "packed", "", "", "560034", "Instant Coffee x3", 747],
    ["DB10234", "9876500033", "Meera S", "2026-11-18T18:22:00", "returned", "Delhivery", "DL883355", "110017", "Cold Brew 6-pack x1", 540],
]

SEED_TICKETS = [
    ["T501", "9876500011", "2026-11-26T11:00:00", "whatsapp", "where is my order??", "open"],
    ["T502", "9876500033", "2026-11-26T12:30:00", "email", "I never got my coffee, refund please", "open"],
]

FIRST_NAMES = [
    "Aarav", "Ananya", "Vikram", "Priya", "Karan", "Sneha", "Siddharth", "Neha",
    "Arjun", "Divya", "Rohan", "Pooja", "Aditya", "Kavya", "Nikhil", "Riya",
    "Varun", "Ishita", "Manish", "Tanvi", "Saurabh", "Shruti", "Deepak", "Nandini",
    "Pranav", "Meghna", "Harsh", "Aditi", "Kunal", "Swati",
]
LAST_INITIALS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

CITIES_PINCODES = [
    "560034", "560001", "560038", "400050", "400001", "400076",
    "110017", "110001", "110048", "500081", "500033", "600001",
    "600020", "411001", "411038", "700001", "380015", "302001",
]

CATALOG = [
    ("Cold Brew 6-pack", 540),
    ("Hazelnut Cold Brew 6-pack", 599),
    ("Beans 250g", 399),
    ("Instant Coffee", 249),
]

COURIERS = [
    ("Delhivery", "DL"),
    ("BlueDart", "BD"),
    ("Xpressbees", "XB"),
    ("Ecom Express", "EC"),
]

TICKET_MESSAGES = {
    "packed": [
        "Order placed days ago, when will it ship?",
        "Any tracking link yet? Still says packed.",
        "Can you dispatch my coffee today please?",
    ],
    "shipped": [
        "where is my order??",
        "Tracking hasn't moved in 4 days, please check.",
        "Courier says in transit for over a week now.",
        "My order is delayed, where is the package?",
    ],
    "delivered": [
        "App says delivered but I didn't receive it.",
        "One bottle in my pack was leaking on arrival.",
        "Can I get an invoice for my delivered order?",
    ],
    "returned": [
        "I never got my coffee, refund please",
        "Why was my parcel marked RTO / returned?",
        "Waiting on refund for returned cold brew order.",
    ],
}


def generate_datasets(
    num_orders: int = 1000,
    num_tickets: int = 80,
    seed: int = 42,
    reference_now: datetime = datetime(2026, 12, 11, 18, 0, 0),
) -> None:
    rng = random.Random(seed)

    # Create ~420 generated customers (excluding the 3 seed customers so their
    # sample order histories & T501/T502 suggested replies remain exact)
    sample_phones = {"9876500011", "9876500022", "9876500033"}
    customers = []
    used_phones = set(sample_phones)
    while len(customers) < 420:
        phone = f"98{rng.randint(10000000, 99999999)}"
        if phone in used_phones:
            continue
        used_phones.add(phone)
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_INITIALS)}"
        pincode = rng.choice(CITIES_PINCODES)
        customers.append((phone, name, pincode))

    orders = list(SEED_ORDERS)
    used_awbs = {row[6] for row in orders if row[6]}

    # Status distribution: realistic D2C mix with ~40 delayed shipped orders (>7 days ago)
    for i in range(len(SEED_ORDERS), num_orders):
        order_id = f"DB{10231 + i}"
        phone, name, pincode = rng.choice(customers)

        # Pick order status and age
        roll = rng.random()
        if roll < 0.56:
            status = "delivered"
            days_ago = rng.randint(3, 35)
        elif roll < 0.78:
            status = "shipped"
            # Mix recent shipped (1-6 days ago) and delayed (>7 days ago)
            days_ago = rng.randint(8, 18) if rng.random() < 0.35 else rng.randint(1, 6)
        elif roll < 0.92:
            status = "packed"
            days_ago = rng.randint(0, 4)
        else:
            status = "returned"
            days_ago = rng.randint(7, 30)

        created_dt = reference_now - timedelta(
            days=days_ago,
            hours=rng.randint(0, 23),
            minutes=rng.randint(0, 59),
        )
        created_at = created_dt.strftime("%Y-%m-%dT%H:%M:%S")

        if status == "packed":
            courier, awb = "", ""
        else:
            courier, prefix = rng.choice(COURIERS)
            while True:
                candidate = f"{prefix}{rng.randint(100000, 999999)}"
                if candidate not in used_awbs:
                    used_awbs.add(candidate)
                    awb = candidate
                    break

        item_name, unit_price = rng.choice(CATALOG)
        qty = rng.choices([1, 2, 3], weights=[0.65, 0.25, 0.10])[0]
        items_str = f"{item_name} x{qty}"
        total = unit_price * qty

        orders.append([
            order_id, phone, name, created_at, status, courier, awb, pincode, items_str, total
        ])

    with ORDERS_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "order_id", "customer_phone", "customer_name", "created_at",
            "status", "courier", "awb", "pincode", "items", "total"
        ])
        writer.writerows(orders)

    # Map customer -> latest order for realistic ticket generation
    latest_by_phone = {}
    for row in orders:
        phone = row[1]
        if phone not in latest_by_phone or row[3] > latest_by_phone[phone][3]:
            latest_by_phone[phone] = row

    tickets = list(SEED_TICKETS)
    # Give a few generated customers multiple open tickets so the >1 open ticket flag triggers
    multi_ticket_phones = [
        row[1] for row in orders[4:100] if row[4] in ("shipped", "returned")
    ][:7]

    eligible_phones = [p for p in latest_by_phone.keys() if p not in sample_phones]
    for idx in range(len(SEED_TICKETS), num_tickets):
        ticket_id = f"T{501 + idx}"
        if idx < 14 and multi_ticket_phones:
            phone = multi_ticket_phones[idx % len(multi_ticket_phones)]
            status = "open"
        else:
            phone = rng.choice(eligible_phones)
            status = "open" if rng.random() < 0.65 else "resolved"

        latest_order = latest_by_phone[phone]
        order_dt = datetime.fromisoformat(latest_order[3])
        ticket_dt = min(
            reference_now - timedelta(minutes=rng.randint(15, 240)),
            order_dt + timedelta(days=rng.randint(1, 6), hours=rng.randint(1, 12)),
        )
        channel = rng.choices(["whatsapp", "email", "instagram"], weights=[0.6, 0.3, 0.1])[0]
        msg = rng.choice(TICKET_MESSAGES[latest_order[4]])

        tickets.append([
            ticket_id,
            phone,
            ticket_dt.strftime("%Y-%m-%dT%H:%M:%S"),
            channel,
            msg,
            status,
        ])

    with TICKETS_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "ticket_id", "customer_phone", "created_at", "channel", "message", "status"
        ])
        writer.writerows(tickets)

    print(f"Generated {len(orders)} orders -> {ORDERS_CSV}")
    print(f"Generated {len(tickets)} tickets -> {TICKETS_CSV}")


if __name__ == "__main__":
    generate_datasets()
