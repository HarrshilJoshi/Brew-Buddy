"""
support_tool/app.py: FastAPI application for Daily Brew's "Where is my order?"
internal support dashboard.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from support_tool import db

STATIC_DIR = Path(__file__).resolve().parent / "static"


class ReplyPayload(BaseModel):
    reply_text: str


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Daily Brew Support — Where Is My Order?", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/stats")
def api_stats():
    return db.get_stats()


@app.get("/api/search")
def api_search(q: str = Query(..., min_length=1, description="Phone, Order ID, or AWB")):
    return db.search_customer_orders(q)


@app.get("/api/tickets")
def api_tickets(include_resolved: bool = False):
    return {"tickets": db.get_open_tickets(include_resolved=include_resolved)}


@app.get("/api/orders/delayed")
def api_delayed_orders():
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM orders WHERE status = 'shipped' ORDER BY created_at ASC"
        ).fetchall()
        delayed = []
        for r in rows:
            d = dict(r)
            meta = db.is_delayed_shipped_order(d["status"], d["created_at"])
            if meta["delayed_over_7d"]:
                d.update(meta)
                delayed.append(d)
        return {"orders": delayed}
    finally:
        conn.close()


@app.post("/api/tickets/{ticket_id}/reply")
def api_reply_ticket(ticket_id: str, payload: ReplyPayload):
    if not payload.reply_text.strip():
        raise HTTPException(status_code=400, detail="Reply text cannot be empty")
    updated = db.send_ticket_reply(ticket_id, payload.reply_text)
    if not updated:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return {"status": "sent", "ticket": updated}
