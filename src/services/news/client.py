from __future__ import annotations

import asyncio
from typing import Any

import httpx

from services.logger import LoggerService, LogInput
from services.news.errors import SearxngError
from services.news.sources import MarketNewsSearchPlan
from services.news.types import NewsArticle, NewsSearchResult, SearxngConfig


class SearxngClient:
    """Thin async client over the SearXNG JSON search API.

    Uses a shared httpx.AsyncClient injected from the composition root.
    """

    def __init__(
        self,
        http: httpx.AsyncClient,
        config: SearxngConfig,
        logger: LoggerService,
    ) -> None:
        self._http = http
        self._config = config
        self._logger = logger
        self._base_url = config.base_url.rstrip("/")

    @property
    def base_url(self) -> str:
        return self._base_url

    async def search(
        self,
        query: str,
        *,
        categories: str | None = None,
        time_range: str | None = None,
    ) -> NewsSearchResult:
        params: dict[str, str] = {
            "q": query,
            "format": "json",
            "categories": categories or self._config.categories,
            "language": self._config.language,
        }
        effective_time_range = time_range or self._config.time_range
        if effective_time_range:
            params["time_range"] = effective_time_range

        try:
            response = await self._http.get(
                f"{self._base_url}/search",
                params=params,
                timeout=self._config.timeout_seconds,
            )
            response.raise_for_status()
            payload: dict[str, Any] = response.json()
        except httpx.HTTPError as exc:
            self._logger.error(
                LogInput(message="SearXNG request failed", data={"query": query}),
                exc,
                "news",
            )
            raise SearxngError(f"SearXNG request failed for query: {query}") from exc

        result = self._parse(query, payload)
        self._logger.info(
            LogInput(
                message="SearXNG search completed",
                data={"query": query, "results": result.number_of_results},
            ),
            "news",
        )
        return result

    async def search_plans(
        self,
        plans: list[MarketNewsSearchPlan],
        *,
        time_range: str | None = None,
    ) -> NewsSearchResult:
        if not plans:
            return NewsSearchResult(query="", number_of_results=0, articles=[])

        if len(plans) == 1:
            plan = plans[0]
            return await self.search(
                plan.query,
                categories=plan.categories,
                time_range=time_range,
            )

        results = await asyncio.gather(
            *[
                self.search(
                    plan.query,
                    categories=plan.categories,
                    time_range=time_range,
                )
                for plan in plans
            ]
        )
        return self._merge_results(results)

    @staticmethod
    def _merge_results(results: list[NewsSearchResult]) -> NewsSearchResult:
        seen_urls: set[str] = set()
        articles: list[NewsArticle] = []
        for result in results:
            for article in result.articles:
                if article.url in seen_urls:
                    continue
                seen_urls.add(article.url)
                articles.append(article)

        return NewsSearchResult(
            query=" | ".join(result.query for result in results),
            number_of_results=len(articles),
            articles=articles,
        )

    async def health(self) -> bool:
        try:
            await self.search("ping", categories="general")
            return True
        except SearxngError:
            return False

    def _parse(self, query: str, payload: dict[str, Any]) -> NewsSearchResult:
        raw_results = payload.get("results") or []
        articles = [self._to_article(item) for item in raw_results if item.get("url")]
        return NewsSearchResult(
            query=query,
            number_of_results=len(articles),
            articles=articles,
        )

    @staticmethod
    def _to_article(item: dict[str, Any]) -> NewsArticle:
        engines = item.get("engines")
        engine = item.get("engine")
        if not engine and isinstance(engines, list) and engines:
            engine = str(engines[0])
        return NewsArticle(
            title=item.get("title") or "",
            url=item["url"],
            content=item.get("content") or "",
            engine=engine,
            published_at=item.get("publishedDate"),
            thumbnail=item.get("thumbnail") or None,
        )
