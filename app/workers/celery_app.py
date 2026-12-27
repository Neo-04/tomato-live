from celery import Celery

from app.config import settings

app = Celery("tomato", broker=settings.celery_broker_url, include=["app.workers.dispatch_tasks"])
app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        name: {"task": f"tomato.{name}", "schedule": 1.0, "options": {"expires": 5}}
        for name in ("poll", "expire")
    },
)
