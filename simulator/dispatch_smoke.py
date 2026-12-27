"""Creates persistent evaluation orders. Use an isolated local API."""
import hmac
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import httpx
from dotenv import load_dotenv

load_dotenv(".env")
timeout = int(os.getenv("OFFER_TIMEOUT_SECONDS", "30"))


def request(method, path, actor=None, **kwargs):
    headers = kwargs.setdefault("headers", {})
    if actor:
        headers["Authorization"] = "Bearer " + actor["token"]
    res = api.request(method, path, **kwargs)
    res.raise_for_status()
    return res.json()


def ping():
    for i, rider in enumerate(riders, 1):
        request("POST", f"riders/{rider['id']}/location", rider,
                json=dict(point, lat=point["lat"] + i * 0.001))


def heartbeat(stop):
    while not stop.wait(5):
        ping()


def ready():
    oid = request("POST", "orders", customer,
                  headers={"Idempotency-Key": str(uuid4())},
                  json=dict(restaurant_id=restaurant["id"], total=500,
                            delivery_location=point))["id"]
    raw = json.dumps(dict(id=str(uuid4()), type="payment.succeeded",
                          data=dict(order_id=oid, amount=500))).encode()
    stamp = str(int(time.time()))
    signature = hmac.digest(secret.encode(), stamp.encode() + b"." + raw, "sha256").hex()
    request("POST", "payments/webhook", content=raw,
            headers={"Content-Type": "application/json",
                     "X-Signature": f"t={stamp},v1={signature}"})
    for status in ("ACCEPTED", "READY"):
        result = request("POST", f"orders/{oid}/status", restaurant, json=dict(status=status))
        assert result["status"] == status
    return oid


def wait_offer(oid, expected, ignored=None):
    end = time.monotonic() + timeout + 20
    while time.monotonic() < end:
        for rider in riders:
            rows = request("GET", f"riders/{rider['id']}/offers", rider)["offers"]
            for offer in rows:
                if offer["order_id"] == oid and offer["offer_id"] != ignored:
                    assert rider == expected, (
                        f"Order {oid}: expected rider {expected['id']}, got {rider['id']}. "
                        "Check for competing orders or riders near the test location."
                    )
                    return offer["offer_id"]
        time.sleep(0.5)
    raise TimeoutError(f"No offer for {oid}")


def scenario(ignore_first):
    oid = ready()
    rider = riders[0]
    offer = wait_offer(oid, rider)
    if ignore_first:
        start = time.monotonic()
        rider = riders[1]
        previous = offer
        offer = wait_offer(oid, rider, previous)
        assert time.monotonic() - start >= timeout - 2
        late = api.post(f"riders/{riders[0]['id']}/offers/{previous}/accept",
                        headers={"Authorization": "Bearer " + riders[0]["token"]})
        assert late.status_code == 409
    result = request("POST", f"riders/{rider['id']}/offers/{offer}/accept", rider)
    assert result == dict(order_id=oid, rider_id=rider["id"])
    assert request("GET", f"orders/{oid}", customer)["rider_id"] == rider["id"]
    for status in ("PICKED_UP", "DELIVERED"):
        result = request("POST", f"orders/{oid}/status", rider, json=dict(status=status))
        assert result["status"] == status
    assert request("GET", f"orders/{oid}", customer)["status"] == "DELIVERED"
    print("Timeout reassignment" if ignore_first else "Nearest rider", oid, "DELIVERED")


if __name__ == "__main__":
    secret = os.getenv("WEBHOOK_SECRET")
    if not secret:
        raise SystemExit("Set WEBHOOK_SECRET for the evaluation server")
    port = int(os.getenv("SMOKE_PORT", "8000"))
    # Space runs apart so leftover READY orders cannot easily reserve our riders.
    point = dict(lat=random.randint(-550, 550) / 10, lng=random.randint(-1700, 1700) / 10)
    print("Dispatch test location", point)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", timeout=20, trust_env=False) as api:
        actors = request("POST", "eval/actors", json=dict(
            riders=3, restaurants=1, customers=1, near=point, rider_capacity=1))
        riders = actors["riders"]
        customer, restaurant = actors["customers"][0], actors["restaurants"][0]
        ping()
        stop = Event()
        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(heartbeat, stop)
            try:
                scenario(False)
                scenario(True)
            finally:
                stop.set()
                task.result()
