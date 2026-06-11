from __future__ import annotations

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from services.logger import LoggerService, LogInput
from services.news.service import NewsService
from services.news.types import NewsSchedulerConfig


class NewsScheduler:
    """Runs news collection on a cron schedule via APScheduler."""

    def __init__(
        self,
        news: NewsService,
        config: NewsSchedulerConfig,
        logger: LoggerService,
    ) -> None:
        self._news = news
        self._config = config
        self._logger = logger
        self._scheduler = AsyncIOScheduler()

    @property
    def cron(self) -> str:
        return self._config.cron

    def start(self) -> None:
        self._scheduler.add_job(
            self._run_collection,
            CronTrigger.from_crontab(self._config.cron),
            id="news-collection",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()
        self._logger.info(
            LogInput(
                message="News scheduler started",
                data={"cron": self._config.cron},
            ),
            "news",
        )

    async def _run_collection(self) -> None:
        await self._news.run_scheduled_collection()

    async def stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            self._logger.info(
                LogInput(message="News scheduler stopped", data={}),
                "news",
            )
