from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    default_benchmark: str = "^NSEI"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()