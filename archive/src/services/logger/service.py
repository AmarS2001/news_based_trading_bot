from __future__ import annotations

import json
import sys
from typing import TextIO

from services.logger.types import LogInput, LogLevel, LogRecord

_LEVEL_COLORS: dict[LogLevel, str] = {
    LogLevel.INFO: "\033[32m",
    LogLevel.ERROR: "\033[31m",
    LogLevel.WARN: "\033[33m",
    LogLevel.DEBUG: "\033[34m",
}
_RESET = "\033[0m"


def _format_error(error: BaseException | str | None) -> str | dict[str, str] | None:
    if error is None:
        return None
    if isinstance(error, str):
        return error
    return {"type": type(error).__name__, "message": str(error)}


class LoggerService:
    def __init__(self, out: TextIO | None = None) -> None:
        self._out = out or sys.stdout

    def info(self, payload: LogInput, tag: str) -> None:
        self._emit(LogLevel.INFO, payload, tag)

    def warn(self, payload: LogInput, tag: str) -> None:
        self._emit(LogLevel.WARN, payload, tag)

    def debug(self, payload: LogInput, tag: str) -> None:
        self._emit(LogLevel.DEBUG, payload, tag)

    def error(
        self,
        payload: LogInput,
        error: BaseException | str | None,
        tag: str,
    ) -> None:
        self._emit(LogLevel.ERROR, payload, tag, error=error)

    def _emit(
        self,
        level: LogLevel,
        payload: LogInput,
        tag: str,
        *,
        error: BaseException | str | None = None,
    ) -> None:
        record = LogRecord(
            level=level,
            message=payload.message,
            data=payload.data,
            error=_format_error(error),
            tag=tag,
            timestamp=LogRecord.utc_timestamp(),
        )
        line = json.dumps(record.model_dump(mode="json", exclude_none=True))
        color = _LEVEL_COLORS[level]
        self._out.write(f"{color}{line}{_RESET}\n")
        self._out.flush()
