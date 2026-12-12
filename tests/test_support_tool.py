import csv
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from support_tool import app as support_app  # noqa: E402
from support_tool import db  # noqa: E402


def test_csv_seed_volumes_and_sample_rows():
    with (ROOT / "support_tool" / "orders.csv").open(encoding="utf-8") as f:
        orders = list(csv.DictReader(f))
    with (ROOT / "support_tool" / "tickets.csv").open(encoding="utf-8") as f:
        tickets = list(csv.DictReader(f))

    assert len(orders) == 1000
    assert len(tickets) == 80
    order_ids = {r["order_id"] for r in orders}
    assert {"DB10231", "DB10232", "DB10233", "DB10234"}.issubset(order_ids)
    ticket_ids = {r["ticket_id"] for r in tickets}
    assert {"T501", "T502"}.issubset(ticket_ids)


def test_sqlite_search_flags_and_sorting(tmp_path):
    test_db = tmp_path / "test_support.db"
    db.init_db(db_path=test_db, force_reseed=True)

    # Search by order_id -> returns ALL of Asha R's orders newest first
    res_order = db.search_customer_orders("DB10231", db_path=test_db)
    assert len(res_order["customers"]) == 1
    asha = res_order["customers"][0]
    assert asha["customer_phone"] == "9876500011"
    assert asha["open_ticket_count"] == 1
    assert asha["has_delayed_order"] is True

    # Verify multi-ticket flag triggers on customers with >1 open ticket
    open_tickets = db.get_open_tickets(db_path=test_db)
    assert any(t["multi_open_tickets"] for t in open_tickets)

    created_dates = [o["created_at"] for o in asha["orders"]]
    assert created_dates == sorted(created_dates, reverse=True)

    matched_orders = [o for o in asha["orders"] if o["matched"]]
    assert len(matched_orders) == 1
    assert matched_orders[0]["order_id"] == "DB10231"
    assert matched_orders[0]["delayed_over_7d"] is True

    # Search by AWB (case-insensitive)
    res_awb = db.search_customer_orders("bd772110", db_path=test_db)
    assert res_awb["customers"][0]["customer_phone"] == "9876500022"
    rohit_orders = res_awb["customers"][0]["orders"]
    assert all(not o["delayed_over_7d"] for o in rohit_orders if o["status"] == "delivered")


def test_suggested_replies_all_statuses():
    for status, expected_phrase in [
        ("packed", "packed and ready"),
        ("shipped", "shipped via"),
        ("delivered", "was delivered"),
        ("returned", "returned/RTO"),
    ]:
        reply = db.build_suggested_reply(
            {
                "order_id": "DB99999",
                "customer_name": "Test User",
                "status": status,
                "courier": "Delhivery",
                "awb": "DL123456",
                "items": "Cold Brew 6-pack x1",
                "delayed_over_7d": False,
            }
        )
        assert expected_phrase in reply


def test_fastapi_endpoints_with_isolated_db(tmp_path, monkeypatch):
    isolated_db = tmp_path / "api_test.db"
    db.init_db(db_path=isolated_db, force_reseed=True)
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", isolated_db)

    with TestClient(support_app.app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "Daily Brew" in home.text

        stats = client.get("/api/stats").json()
        assert stats["total_orders"] == 1000
        assert stats["total_tickets"] == 80
        assert stats["delayed_shipped_orders"] > 0
        assert stats["multi_ticket_customers"] > 0

        search = client.get("/api/search", params={"q": "9876500011"}).json()
        assert len(search["customers"]) == 1
        assert search["customers"][0]["customer_name"] == "Asha R"

        tickets = client.get("/api/tickets").json()["tickets"]
        assert any(t["ticket_id"] == "T501" for t in tickets)

        reply_res = client.post(
            "/api/tickets/T501/reply",
            json={"reply_text": "Custom edited reply for Asha."},
        )
        assert reply_res.status_code == 200
        assert reply_res.json()["ticket"]["status"] == "resolved"
        assert reply_res.json()["ticket"]["reply_text"] == "Custom edited reply for Asha."
