from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LogLevel(StrEnum):
    INFO = "info"
    ERROR = "error"
    WARN = "warn"
    DEBUG = "debug"


class LogInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class LogRecord(BaseModel):
    """Field order is the JSON key order; timestamp is always last."""

    model_config = ConfigDict(frozen=True)

    level: LogLevel
    message: str
    data: dict[str, Any]
    error: str | dict[str, str] | None = None
    tag: str
    timestamp: str

    @staticmethod
    def utc_timestamp() -> str:
        return datetime.now(UTC).isoformat()
