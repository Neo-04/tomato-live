import json
import logging
from functools import wraps

from app.config import settings
from app.services import dispatch_service, offer_service
from app.workers.celery_app import app

log = logging.getLogger(__name__)


def periodic_task(fn):
    @app.task(bind=True, name=f"tomato.{fn.__name__}", max_retries=3)
    @wraps(fn)
    def run(self, *args):
        try:
            return fn(*args)
        except Exception as exc:
            # Never serialize dependency exceptions containing URLs, headers or bodies.
            log.warning(json.dumps({"task": fn.__name__, "error": type(exc).__name__}))
            raise self.retry(countdown=settings.dispatch_retry_seconds, expires=60) from None

    return run


@periodic_task
def poll():
    for job in dispatch_service.claim():
        match_order.delay(job)


@periodic_task
def match_order(job):
    result = dispatch_service.dispatch(job)
    log.info(json.dumps({"order_id": job["order_id"], "result": result}))


@periodic_task
def expire():
    count = offer_service.expire()
    if count:
        log.info(json.dumps({"expired": count}))
