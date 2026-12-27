from fastapi import APIRouter, Depends, HTTPException
from pwdlib import PasswordHash

from app.database import db
from app.schemas import Credentials
from app.services.security import current, key, token

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
hasher = PasswordHash.recommended()


def session(a):
    return dict(id=a["id"], role=a["role"], token=token(a))


@router.post("/register", status_code=201)
def register(body: Credentials):
    key()
    actor = dict(
        email=str(body.email).lower(),
        role="customer",
        password_hash=hasher.hash(body.password),
    )
    return session(db().table("actors").insert(actor).execute().data[0])


@router.post("/login")
def login(body: Credentials):
    rows = (
        db()
        .table("actors")
        .select("id,role,password_hash")
        .eq("email", str(body.email).lower())
        .execute()
        .data
    )
    if not rows or not hasher.verify(body.password, rows[0]["password_hash"]):
        raise HTTPException(401, "Invalid credentials")
    return session(rows[0])


@router.get("/me")
def me(user=Depends(current)):
    return dict(id=user["sub"], role=user["role"])
