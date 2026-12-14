from __future__ import annotations

import asyncio

import discord
from discord.ext import commands

from services.discord.context import DiscordCommandContext
from services.discord.errors import DiscordNotConfiguredError
from services.discord.runner import DiscordCommandRunner
from services.discord.types import DiscordBotConfig, DiscordStatus
from services.logger import LoggerService, LogInput
from services.news.service import NewsService


def _content_without_mention(message: discord.Message, user: discord.ClientUser) -> str:
    content = message.content
    content = content.replace(f"<@{user.id}>", "")
    content = content.replace(f"<@!{user.id}>", "")
    return content.strip()


class DiscordService:
    """Discord bot service with Typer-based CLI commands."""

    def __init__(
        self,
        *,
        token: str | None,
        logger: LoggerService,
        config: DiscordBotConfig | None = None,
        news: NewsService | None = None,
        command_runner: DiscordCommandRunner | None = None,
    ) -> None:
        self._token = token.strip() if token and token.strip() else None
        self._logger = logger
        self._config = config or DiscordBotConfig()
        self._news = news
        self._command_runner = command_runner or DiscordCommandRunner()
        self._bot: commands.Bot | None = None
        self._status = (
            DiscordStatus.NOT_CONFIGURED if not self._token else DiscordStatus.READY
        )

    @property
    def status(self) -> DiscordStatus:
        return self._status

    @property
    def is_configured(self) -> bool:
        return self._token is not None

    @property
    def bot(self) -> commands.Bot | None:
        return self._bot

    def build_intents(self) -> discord.Intents:
        intents = discord.Intents.default()
        intents.guilds = self._config.guilds_intent
        intents.message_content = self._config.message_content_intent
        intents.members = self._config.members_intent
        return intents

    def create_bot(self) -> commands.Bot:
        if not self._token:
            raise DiscordNotConfiguredError()

        if self._bot is not None:
            return self._bot

        bot = commands.Bot(
            command_prefix=self._config.command_prefix,
            intents=self.build_intents(),
        )
        self._register_core_events(bot)
        self._register_message_handler(bot)
        self._bot = bot
        self._status = DiscordStatus.READY
        return bot

    def _register_core_events(self, bot: commands.Bot) -> None:
        @bot.event
        async def on_ready() -> None:
            user = bot.user
            self._logger.info(
                LogInput(
                    message="Discord bot connected",
                    data={
                        "bot_id": str(user.id) if user else None,
                        "bot_name": user.name if user else None,
                        "guild_count": len(bot.guilds),
                    },
                ),
                "discord",
            )

    def _register_message_handler(self, bot: commands.Bot) -> None:
        @bot.event
        async def on_message(message: discord.Message) -> None:
            if message.author.bot:
                return

            if bot.user and bot.user in message.mentions:
                text = _content_without_mention(message, bot.user)
                reply = await self._dispatch_command(message, text)
                if reply is not None:
                    await message.reply(reply)
                return

            if message.content.strip().lower() == "ping":
                await message.channel.send("pong")

    async def _dispatch_command(
        self,
        message: discord.Message,
        text: str,
    ) -> str | None:
        ctx = DiscordCommandContext(
            message=message,
            logger=self._logger,
            news=self._news,
        )
        try:
            return await self._command_runner.dispatch(text, ctx)
        except Exception as exc:
            self._logger.error(
                LogInput(
                    message="Discord command failed",
                    data={"text": text},
                ),
                exc,
                "discord",
            )
            return "Command failed. Check logs for details."

    async def start(self) -> None:
        bot = self.create_bot()
        self._status = DiscordStatus.RUNNING
        self._logger.info(
            LogInput(message="Starting Discord bot", data={}),
            "discord",
        )
        try:
            await bot.start(self._token)
        except asyncio.CancelledError:
            self._logger.info(
                LogInput(message="Discord bot run cancelled", data={}),
                "discord",
            )
            raise

    async def stop(self) -> None:
        if self._bot is None:
            self._status = DiscordStatus.STOPPED
            return

        await self._bot.close()
        self._bot = None
        self._status = DiscordStatus.STOPPED
        self._logger.info(
            LogInput(message="Discord bot stopped", data={}),
            "discord",
        )
