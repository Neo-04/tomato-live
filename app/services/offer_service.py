from datetime import datetime, timezone

from app.config import settings
from app.database import db


def inbox(rider_id):
    rows = (
        db()
        .table("offers")
        .select("offer_id:id,order_id")
        .eq("rider_id", str(rider_id))
        .eq("status", "PENDING")
        .gt("expires_at", datetime.now(timezone.utc).isoformat())
        .execute()
        .data
    )
    return {"offers": rows}


def accept(rider_id, offer_id):
    params = dict(r=str(rider_id), f=str(offer_id))
    return db().rpc("accept_offer", params).execute().data


def expire():
    return db().rpc("expire_offers", {"batch_size": settings.dispatch_batch_size}).execute().data
