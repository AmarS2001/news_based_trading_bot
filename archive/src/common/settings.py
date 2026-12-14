from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_env: str = "development"
    log_level: str = "info"
    discord_bot_token: str | None = Field(
        default=None,
        alias="DISCORD_BOT_TOKEN",
    )
    sqlite_db_path: Path = Field(
        default=Path("data/t_bot.db"),
        alias="SQLITE_DB_PATH",
    )
    searxng_base_url: str = Field(
        default="http://localhost:8080",
        alias="SEARXNG_BASE_URL",
    )
    news_cron: str = Field(
        default="* * * * *",
        alias="NEWS_CRON",
    )
    news_time_range: str | None = Field(
        default="week",
        alias="NEWS_TIME_RANGE",
    )
    news_dedup_lookback_days: int = Field(
        default=30,
        alias="NEWS_DEDUP_LOOKBACK_DAYS",
    )

    @field_validator("discord_bot_token", mode="before")
    @classmethod
    def empty_token_to_none(cls, value: object) -> object:
        if value == "" or value is None:
            return None
        return value

    @field_validator("sqlite_db_path", mode="before")
    @classmethod
    def coerce_db_path(cls, value: object) -> Path:
        if value is None or value == "":
            return Path("data/t_bot.db")
        return Path(value) if not isinstance(value, Path) else value

    def resolved_sqlite_path(self, project_root: Path) -> Path:
        if self.sqlite_db_path.is_absolute():
            return self.sqlite_db_path
        return project_root / self.sqlite_db_path


def load_settings(env_file: Path) -> Settings:
    return Settings(_env_file=env_file)
