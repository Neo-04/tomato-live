from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from httpx import HTTPError as NetworkError
from postgrest.exceptions import APIError
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException as HTTPError

from app.database import db
from app.redis_client import cache
from app.routes import auth, evaluation, orders, payments, riders, support, tracking

app = FastAPI(title="Tomato Live", version="0.1.0")
for module in (auth, evaluation, orders, payments, riders, support, tracking):
    app.include_router(module.router)


def error(status, message):
    return JSONResponse(
        {"error": {"code": status, "message": message}}, status_code=status
    )


@app.exception_handler(HTTPError)
async def http_error(request, exc):
    return error(exc.status_code, exc.detail)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    first = exc.errors()[0]
    return error(422, ".".join(map(str, first["loc"])) + " " + first["msg"])


@app.exception_handler(APIError)
async def database_error(request, exc):
    if exc.code in ("PT409", "PT404", "PT422"):
        return error(int(exc.code[2:]), exc.message)
    if exc.code == "23505":
        return error(409, "Duplicate record")
    return error(503, "Database operation failed")


@app.exception_handler(NetworkError)
@app.exception_handler(RedisError)
async def dependency_error(request, exc):
    return error(503, "Dependency unavailable")


@app.exception_handler(Exception)
async def unexpected(request, exc):
    return error(500, "Internal server error")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    db().table("actors").select("id").limit(1).execute()
    cache.ping()
    return {"database": "ok", "redis": "ok"}
