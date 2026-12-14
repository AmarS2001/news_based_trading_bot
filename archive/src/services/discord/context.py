from __future__ import annotations

from dataclasses import dataclass

import discord

from services.logger import LoggerService
from services.news.service import NewsService


@dataclass(frozen=True, slots=True)
class DiscordCommandContext:
    message: discord.Message
    logger: LoggerService
    news: NewsService | None = None
