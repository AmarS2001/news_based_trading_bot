from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class DiscordStatus(StrEnum):
    NOT_CONFIGURED = "not_configured"
    READY = "ready"
    RUNNING = "running"
    STOPPED = "stopped"


class DiscordBotConfig(BaseModel):
    """Bot options passed at wiring time; extend as features are added."""

    model_config = ConfigDict(frozen=True)

    command_prefix: str = "!"
    message_content_intent: bool = True
    members_intent: bool = False
    guilds_intent: bool = True
