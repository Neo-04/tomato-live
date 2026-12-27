from pydantic import PositiveFloat, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    supabase_url: str = ""
    supabase_key: str = ""
    jwt_secret: str = ""
    enable_eval: bool = False
    webhook_secret: str = ""
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    dispatch_radius_km: PositiveFloat = 5
    dispatch_retry_seconds: PositiveInt = 5
    offer_timeout_seconds: PositiveInt = 30
    rider_offline_seconds: PositiveInt = 60
    dispatch_batch_size: PositiveInt = 50
    dispatch_lock_seconds: PositiveInt = 30


settings = Settings()
