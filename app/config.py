from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    supabase_url: str = ""
    supabase_key: str = ""
    jwt_secret: str = ""
    enable_eval: bool = False
    webhook_secret: str = ""
    redis_url: str = "redis://localhost:6379/0"


settings = Settings()
