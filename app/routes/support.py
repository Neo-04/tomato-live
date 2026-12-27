from fastapi import APIRouter, Depends, HTTPException

from app.schemas import Question
from app.services.security import current, require

router = APIRouter(tags=["Planned"])


@router.post("/api/support/ask", status_code=501)
def ask(body: Question, user=Depends(current)):
    require(user, "customer")
    raise HTTPException(501, "AI tool calling is planned")
