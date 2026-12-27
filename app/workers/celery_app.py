from celery import Celery

from app.config import settings

app = Celery("tomato", broker=settings.redis_url)
