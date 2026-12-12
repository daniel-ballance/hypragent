"""Centralized application configuration."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="RELAY_",
        env_file=".env",
        extra="ignore",
    )

    debug: bool = False


def load_settings() -> Settings:
    """Load validated settings for the current environment."""
    return Settings()
