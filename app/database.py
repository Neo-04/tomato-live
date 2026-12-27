from functools import lru_cache

from fastapi import HTTPException
from supabase import create_client

from .config import settings


@lru_cache
def db():
    if not settings.supabase_url or not settings.supabase_key:
        raise HTTPException(503, "Configure Supabase")
    return create_client(settings.supabase_url, settings.supabase_key)
