from __future__ import annotations

from collections.abc import Iterable

from services.logger import LoggerService, LogInput
from services.news.client import SearxngClient
from services.news.dedup import NewsDeduplicator
from services.news.repository import NewsRepository
from services.news.sources import build_market_search_plans
from services.news.types import (
    DedupResult,
    NewsCollectionResult,
    NewsFingerprint,
    NewsSchedulerConfig,
    NewsSearchResult,
    WatchedSymbol,
)


class NewsService:
    """Market-news capability backed by SearXNG with SQLite persistence."""

    def __init__(
        self,
        search_client: SearxngClient,
        deduplicator: NewsDeduplicator,
        repository: NewsRepository,
        logger: LoggerService,
        scheduler_config: NewsSchedulerConfig | None = None,
    ) -> None:
        self._search = search_client
        self._deduplicator = deduplicator
        self._repository = repository
        self._logger = logger
        self._scheduler_config = scheduler_config or NewsSchedulerConfig()

    async def initialize(self) -> None:
        await self._repository.init_schema()
        self._logger.info(
            LogInput(message="News database schema ready", data={}),
            "news",
        )

    async def pick_symbol(
        self,
        symbol: str,
        *,
        requested_by: str | None = None,
        channel_id: str | None = None,
        guild_id: str | None = None,
    ) -> WatchedSymbol:
        watched = await self._repository.upsert_watched_symbol(
            symbol,
            requested_by=requested_by,
            channel_id=channel_id,
            guild_id=guild_id,
        )
        self._logger.info(
            LogInput(
                message="Symbol picked for news tracking",
                data={"symbol": watched.symbol, "requested_by": requested_by},
            ),
            "news",
        )
        result = await self.collect_and_store(watched.symbol)
        self._logger.info(
            LogInput(
                message="Initial news fetch after pick",
                data={
                    "symbol": watched.symbol,
                    "fetched": result.fetched,
                    "inserted": result.inserted,
                },
            ),
            "news",
        )
        return watched

    async def search_market_news(
        self,
        query: str,
        *,
        time_range: str | None = None,
    ) -> NewsSearchResult:
        effective_time_range = time_range or self._scheduler_config.time_range
        plans = build_market_search_plans(query)
        return await self._search.search_plans(
            plans,
            time_range=effective_time_range,
        )

    async def collect_unique_news(
        self,
        query: str,
        *,
        existing: Iterable[NewsFingerprint] = (),
        time_range: str | None = None,
    ) -> DedupResult:
        result = await self.search_market_news(query, time_range=time_range)
        deduped = self._deduplicator.deduplicate(result.articles, existing=existing)
        self._logger.info(
            LogInput(
                message="News deduplicated",
                data={
                    "query": query,
                    "fetched": result.number_of_results,
                    "unique": deduped.unique_count,
                    "duplicates": deduped.duplicate_count,
                },
            ),
            "news",
        )
        return deduped

    async def collect_and_store(self, symbol: str) -> NewsCollectionResult:
        normalized = symbol.strip().upper()
        existing = await self._repository.load_fingerprints(
            normalized,
            lookback_days=self._scheduler_config.dedup_lookback_days,
        )
        deduped = await self.collect_unique_news(normalized, existing=existing)
        inserted = await self._repository.insert_articles(normalized, deduped.unique)
        result = NewsCollectionResult(
            symbol=normalized,
            fetched=deduped.unique_count + deduped.duplicate_count,
            unique=deduped.unique_count,
            duplicates=deduped.duplicate_count,
            inserted=inserted,
        )
        log_data = result.model_dump()
        if result.fetched > 0 and result.unique == 0:
            log_data["note"] = "all articles were duplicates of stored news"
        self._logger.info(
            LogInput(message="News collection stored", data=log_data),
            "news",
        )
        return result

    async def run_scheduled_collection(self) -> None:
        symbols = await self._repository.list_active_symbols()
        if not symbols:
            self._logger.info(
                LogInput(message="News cron skipped — no picked symbols", data={}),
                "news",
            )
            return

        self._logger.info(
            LogInput(
                message="News cron started",
                data={"symbols": symbols, "cron": self._scheduler_config.cron},
            ),
            "news",
        )
        for symbol in symbols:
            try:
                await self.collect_and_store(symbol)
            except Exception as exc:
                self._logger.error(
                    LogInput(
                        message="News cron failed for symbol",
                        data={"symbol": symbol},
                    ),
                    exc,
                    "news",
                )

    async def is_backend_healthy(self) -> bool:
        healthy = await self._search.health()
        self._logger.info(
            LogInput(
                message="SearXNG backend health check",
                data={"healthy": healthy, "base_url": self._search.base_url},
            ),
            "news",
        )
        return healthy
