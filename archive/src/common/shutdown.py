from __future__ import annotations

from typing import Protocol

from services.logger import LoggerService, LogInput


class Stoppable(Protocol):
    async def stop(self) -> None: ...


class ShutdownCoordinator:
    """Stops registered services in reverse registration order."""

    def __init__(self, logger: LoggerService) -> None:
        self._logger = logger
        self._services: list[tuple[str, Stoppable]] = []

    def register(self, name: str, service: Stoppable) -> None:
        self._services.append((name, service))

    async def shutdown(self) -> None:
        if not self._services:
            return

        self._logger.info(
            LogInput(
                message="Shutting down services",
                data={"services": [name for name, _ in self._services]},
            ),
            "shutdown",
        )

        for name, service in reversed(self._services):
            try:
                await service.stop()
                self._logger.info(
                    LogInput(message="Service stopped", data={"service": name}),
                    "shutdown",
                )
            except Exception as exc:
                self._logger.error(
                    LogInput(
                        message="Service stop failed",
                        data={"service": name},
                    ),
                    exc,
                    "shutdown",
                )
