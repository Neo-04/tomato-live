from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.config import settings
from app.main import app
from app.services import dispatch_service, offer_service
from app.services.location_service import nearest_online
from app.services.security import token
from app.workers import dispatch_tasks


def test_geo_order_and_presence(monkeypatch):
    cache = MagicMock()
    monkeypatch.setattr(settings, "dispatch_radius_km", 5)
    riders = [str(uuid4()) for _ in range(3)]
    cache.geosearch.return_value = riders + ["invalid"]
    cache.mget.return_value = [None, "1", "1", "1"]
    assert nearest_online(cache, 28, 77) == riders[1:]
    cache.geosearch.assert_called_once_with(
        "riders:geo", longitude=77, latitude=28, radius=5, unit="km", sort="ASC"
    )
    cache.mget.assert_called_once_with([f"online:{x}" for x in riders + ["invalid"]])


def test_duplicate_task_uses_same_lease(monkeypatch):
    job = dict(order_id=str(uuid4()), token=str(uuid4()), lat=28, lng=77)
    client = MagicMock()
    cache = MagicMock()
    cache.geosearch.return_value = []
    monkeypatch.setattr(dispatch_service, "db", lambda: client)
    monkeypatch.setattr(dispatch_service, "cache", cache)
    response = client.rpc.return_value.execute.return_value
    for outcome in ("offered", "stale"):
        response.data = outcome
        dispatch_tasks.match_order.apply(args=[job], throw=True)
    assert client.rpc.call_count == 2
    assert client.rpc.call_args_list[0] == client.rpc.call_args_list[1]
    assert client.rpc.call_args.args[1]["token"] == job["token"]
    cache.mget.assert_not_called()


def test_rider_contract(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "x" * 48)
    client = TestClient(app)
    rider, other, offer, order = [str(uuid4()) for _ in range(4)]
    headers = {"Authorization": "Bearer " + token(dict(id=rider, role="rider"))}
    db = MagicMock()
    monkeypatch.setattr(offer_service, "db", lambda: db)
    rows = [dict(offer_id=offer, order_id=order)]
    inbox = db.table.return_value.select.return_value.eq.return_value.eq.return_value
    inbox.gt.return_value.execute.return_value.data = rows
    path = f"/api/riders/{rider}/offers"
    assert client.get(path, headers=headers).json() == {"offers": rows}
    assert client.post(f"/api/riders/{other}/location", headers=headers,
                       json=dict(lat=28, lng=77)).status_code == 403
    assert client.post(f"/api/riders/{other}/offers/{offer}/accept", headers=headers).status_code == 403
    db.rpc.return_value.execute.side_effect = APIError(dict(
        code="PT409", message="Expired", details=None, hint=None))
    assert client.post(f"{path}/{offer}/accept", headers=headers).status_code == 409
    db.rpc.assert_called_once_with("accept_offer", dict(r=rider, f=offer))
