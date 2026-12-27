import hmac
import time

from fastapi import APIRouter, Header, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.database import db
from app.schemas import Event

router = APIRouter(tags=["Payments"])


@router.post("/api/payments/webhook")
async def webhook(request: Request, body: Event, x_signature: str = Header()):
    if not settings.webhook_secret:
        raise HTTPException(503, "Webhook disabled")
    try:
        fields = dict(field.strip().split("=", 1) for field in x_signature.split(","))
        t = fields["t"]
        digest = hmac.digest(
            settings.webhook_secret.encode(),
            t.encode() + b"." + await request.body(),
            "sha256",
        ).hex()
        if abs(time.time() - int(t)) <= 300 and hmac.compare_digest(
            digest, fields["v1"]
        ):

            def record():
                return (
                    db()
                    .rpc(
                        "record_payment",
                        dict(
                            e=body.id,
                            oid=str(body.data.order_id),
                            amt=str(body.data.amount),
                        ),
                    )
                    .execute()
                    .data
                )

            return await run_in_threadpool(record)
    except (ValueError, KeyError, TypeError):
        pass
    raise HTTPException(401, "Invalid or stale signature")
