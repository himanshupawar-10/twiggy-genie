"""All settings in one place. Values come from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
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
    # Optional, for better voice: the full address of a gpt-transcribe deployment, and its own key.
    azure_transcribe_url: str = ""
    azure_transcribe_key: str = ""

    @field_validator("public_url")
    @classmethod
    def no_slash_at_the_end(cls, url: str) -> str:
        return url.rstrip("/")

    @field_validator("azure_openai_base_url")
    @classmethod
    def add_api_path(cls, url: str) -> str:
        """Azure shows the address without the path the OpenAI client needs, so both forms are accepted."""
        return url if not url or "/openai/" in url else url.rstrip("/") + "/openai/v1/"


@lru_cache
def settings() -> Settings:
    return Settings()
