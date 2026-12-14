import asyncio
import signal
from pathlib import Path

import httpx
from dotenv import load_dotenv

from common import Database, ShutdownCoordinator, load_settings
from services.discord import DiscordBotConfig, DiscordService
from services.logger import LoggerService, LogInput
from services.news import (
    NewsDeduplicator,
    NewsRepository,
    NewsScheduler,
    NewsSchedulerConfig,
    NewsService,
    SearxngClient,
    SearxngConfig,
)


def _project_root() -> Path:
    for path in (Path.cwd(), *Path.cwd().parents):
        if (path / "pyproject.toml").is_file():
            return path
    return Path.cwd()


def _register_shutdown_signals(
    loop: asyncio.AbstractEventLoop,
    shutdown_event: asyncio.Event,
    logger: LoggerService,
) -> None:
    def request_shutdown() -> None:
        if shutdown_event.is_set():
            return
        logger.info(
            LogInput(message="Shutdown signal received", data={}),
            "shutdown",
        )
        shutdown_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, request_shutdown)
        except NotImplementedError:
            pass


async def _run_discord_until_shutdown(
    discord: DiscordService,
    shutdown_event: asyncio.Event,
) -> None:
    discord_task = asyncio.create_task(discord.start(), name="discord-bot")
    try:
        await shutdown_event.wait()
    finally:
        discord_task.cancel()
        try:
            await discord_task
        except asyncio.CancelledError:
            pass


async def run() -> None:
    root = _project_root()
    env_file = root / ".env"
    load_dotenv(env_file)
    settings = load_settings(env_file)

    logger = LoggerService()
    db = Database(settings.resolved_sqlite_path(root))
    await db.connect()
    logger.info(
        LogInput(message="SQLite connected", data={"path": str(db.path)}),
        "database",
    )

    http = httpx.AsyncClient(headers={"User-Agent": "t-bot/0.1 (+news-service)"})
    searxng_client = SearxngClient(
        http=http,
        config=SearxngConfig(base_url=settings.searxng_base_url),
        logger=logger,
    )

    scheduler_config = NewsSchedulerConfig(
        cron=settings.news_cron,
        time_range=settings.news_time_range,
        dedup_lookback_days=settings.news_dedup_lookback_days,
    )
    news_repository = NewsRepository(db)
    news = NewsService(
        search_client=searxng_client,
        deduplicator=NewsDeduplicator(),
        repository=news_repository,
        logger=logger,
        scheduler_config=scheduler_config,
    )
    await news.initialize()

    news_scheduler = NewsScheduler(news, scheduler_config, logger)
    news_scheduler.start()

    # Run once at startup so picked symbols are not waiting for the next cron tick.
    await news.run_scheduled_collection()

    discord = DiscordService(
        token=settings.discord_bot_token,
        logger=logger,
        config=DiscordBotConfig(),
        news=news,
    )

    shutdown = ShutdownCoordinator(logger)
    shutdown.register("database", db)
    shutdown.register("news_scheduler", news_scheduler)
    shutdown.register("discord", discord)

    logger.info(
        LogInput(
            message="Application started",
            data={
                "app_env": settings.app_env,
                "log_level": settings.log_level,
                "discord_status": discord.status.value,
                "sqlite_path": str(db.path),
                "searxng_base_url": searxng_client.base_url,
                "news_cron": scheduler_config.cron,
            },
        ),
        "startup",
    )

    await news.is_backend_healthy()

    shutdown_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    _register_shutdown_signals(loop, shutdown_event, logger)

    try:
        if discord.is_configured:
            await _run_discord_until_shutdown(discord, shutdown_event)
            return

        logger.warn(
            LogInput(
                message="Discord bot token not set",
                data={"env_var": "DISCORD_BOT_TOKEN"},
            ),
            "discord",
        )
        # Keep process alive for cron when Discord is not configured.
        await shutdown_event.wait()
    finally:
        await shutdown.shutdown()
        await http.aclose()


def main() -> None:
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
