import hmac
import json
import time
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.routes import auth, evaluation, payments, riders
from app.services.security import token

client = TestClient(app)


@pytest.fixture(autouse=True)
def secrets(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "x" * 48)
    monkeypatch.setattr(settings, "webhook_secret", "test")
    monkeypatch.setattr(settings, "enable_eval", False)


def test_docs():
    assert client.get("/docs").status_code == 200
    assert len(client.get("/openapi.json").json()["paths"]) == 15
    assert client.get("/api/auth/me").status_code == 401


def test_actors(monkeypatch):
    data = dict(
        riders=100,
        customers=300,
        restaurants=10,
        rider_capacity=2,
        near=dict(lat=28, lng=77),
    )
    assert client.post("/api/eval/actors", json=data).status_code == 404
    monkeypatch.setattr(settings, "enable_eval", True)
    mock = MagicMock()
    monkeypatch.setattr(evaluation, "db", lambda: mock)
    res = client.post("/api/eval/actors", json=data).json()
    assert len(mock.table.return_value.insert.call_args.args[0]) == 410
    for group, rows in res.items():
        assert len(rows) == data[group]
        assert set(rows[0]) == (
            {"id", "token", "capacity"} if group == "riders" else {"id", "token"}
        )
    headers = {"Authorization": "Bearer " + res["customers"][0]["token"]}
    assert client.get("/api/auth/me", headers=headers).json()["role"] == "customer"
    assert (
        client.get(
            "/api/riders/" + res["riders"][0]["id"] + "/offers", headers=headers
        ).status_code
        == 403
    )
    assert client.post("/api/orders", json={}, headers=headers).status_code == 422


def test_payment(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(payments, "db", lambda: mock)
    mock.rpc.return_value.execute.return_value.data = {"paid": True}
    raw = json.dumps(
        dict(
            id="event",
            type="payment.succeeded",
            data=dict(order_id=str(uuid4()), amount=500),
        )
    )
    t = str(int(time.time()))
    sig = hmac.digest(b"test", (t + "." + raw).encode(), "sha256").hex()

    def send(body):
        return client.post(
            "/api/payments/webhook",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Signature": f"t={t},v1={sig}",
            },
        )

    assert send(raw + " ").status_code == 401
    assert send(raw).json() == {"paid": True}


def test_register(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(auth, "db", lambda: mock)
    data = dict(email="hello@example.org", password="fakepassword")
    assert (
        client.post("/api/auth/register", json=dict(data, role="admin")).status_code
        == 422
    )
    row = dict(id=str(uuid4()), role="customer")
    mock.table.return_value.insert.return_value.execute.return_value.data = [row]
    assert client.post("/api/auth/register", json=data).status_code == 201
    stored = mock.table.return_value.insert.call_args.args[0]
    assert stored["password_hash"] != data["password"]
    mock.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        row | stored
    ]
    assert client.post("/api/auth/login", json=data).status_code == 200


def test_location(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(riders, "cache", mock)
    uid = str(uuid4())
    headers = {"Authorization": "Bearer " + token(dict(id=uid, role="rider"))}
    assert (
        client.post(
            f"/api/riders/{uid}/location", json=dict(lat=28, lng=77), headers=headers
        ).status_code
        == 200
    )
    pipe = mock.pipeline.return_value.__enter__.return_value
    pipe.geoadd.assert_called_once_with("riders:geo", [77, 28, uid])
    pipe.set.assert_called_once_with(f"online:{uid}", "1", ex=60)
