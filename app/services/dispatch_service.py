from app.config import settings
from app.database import db
from app.redis_client import cache
from app.services.location_service import nearest_online


def claim():
    params = dict(batch_size=settings.dispatch_batch_size, lock_seconds=settings.dispatch_lock_seconds)
    return db().rpc("claim_dispatch", params).execute().data


def dispatch(job):
    params = dict(
        oid=job["order_id"],
        token=job["token"],
        candidates=nearest_online(cache, job["lat"], job["lng"]),
        retry_seconds=settings.dispatch_retry_seconds,
        timeout_seconds=settings.offer_timeout_seconds,
    )
    return db().rpc("dispatch_order", params).execute().data
