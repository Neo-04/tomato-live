from uuid import uuid4

from fastapi import APIRouter, HTTPException

from app.config import settings
from app.database import db
from app.schemas import Seed
from app.services.security import key, token

router = APIRouter(tags=["Evaluation"])


@router.post("/api/eval/actors")
def actors(body: Seed):
    if not settings.enable_eval:
        raise HTTPException(404, "Evaluation disabled")
    key()
    rows = []
    result = {"riders": [], "restaurants": [], "customers": []}
    for group in result:
        for _ in range(getattr(body, group)):
            row = dict(
                id=str(uuid4()),
                role=group[:-1],
                is_eval=True,
                capacity=None,
                lat=None,
                lng=None,
            )
            info = {"id": row["id"], "token": token(row)}
            if group == "riders":
                row["capacity"] = info["capacity"] = body.rider_capacity
            row.update(body.near.model_dump())
            rows.append(row)
            result[group].append(info)
    if rows:
        db().table("actors").insert(rows, returning="minimal").execute()
    return result
