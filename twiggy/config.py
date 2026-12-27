"""All settings in one place. Values come from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = ""
    # Address the site is reached at, e.g. https://twiggy-genie.vercel.app
    public_url: str = "http://127.0.0.1:8000"

    azure_openai_base_url: str = ""
    azure_openai_api_key: str = ""
    azure_deployment_mini: str = ""
    azure_deployment_sol: str = ""


@lru_cache
def settings() -> Settings:
    return Settings()
