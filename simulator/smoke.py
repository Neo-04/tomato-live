"""Exercise a local evaluation server. Creates persistent test records."""

import hmac
import json
import time
import uuid

import httpx
from dotenv import dotenv_values

secret = dotenv_values(".env")["WEBHOOK_SECRET"]
if not secret:
    raise SystemExit("Set a test WEBHOOK_SECRET in .env")
api = httpx.Client(base_url="http://127.0.0.1:8000/api/", timeout=20, trust_env=False)


def post(path, body, actor=None, **headers):
    if actor:
        headers["Authorization"] = "Bearer " + actor["token"]
    res = api.post(path, json=body, headers=headers)
    res.raise_for_status()
    return res.json()


point = dict(lat=28.61, lng=77.20)
actors = post(
    "eval/actors",
    dict(riders=1, customers=1, restaurants=1, near=point, rider_capacity=2),
)
c, r, d = [actors[g][0] for g in ("customers", "restaurants", "riders")]
post(f"riders/{d['id']}/location", point, d)
order = dict(
    restaurant_id=r["id"], total=500, delivery_location=dict(lat=28.62, lng=77.22)
)
header = {"Idempotency-Key": str(uuid.uuid4())}
oid = post("orders", order, c, **header)["id"]
assert post("orders", order, c, **header)["id"] == oid
raw = json.dumps(
    dict(
        id=str(uuid.uuid4()),
        type="payment.succeeded",
        data=dict(order_id=oid, amount=500),
    )
)
t = str(int(time.time()))
sig = hmac.digest(secret.encode(), (t + "." + raw).encode(), "sha256").hex()
api.post(
    "payments/webhook",
    content=raw,
    headers={"Content-Type": "application/json", "X-Signature": f"t={t},v1={sig}"},
).raise_for_status()
for s in ("ACCEPTED", "READY"):
    assert post(f"orders/{oid}/status", {"status": s}, r)["status"] == s
print("Order ready and queued", oid)
