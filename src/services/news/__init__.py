from services.news.client import SearxngClient
from services.news.dedup import NewsDeduplicator
from services.news.errors import SearxngError
from services.news.repository import NewsRepository
from services.news.scheduler import NewsScheduler
from services.news.service import NewsService
from services.news.types import (
    DedupConfig,
    DedupedArticle,
    DedupResult,
    DuplicateArticle,
    DuplicateMatch,
    NewsArticle,
    NewsCollectionResult,
    NewsFingerprint,
    NewsSchedulerConfig,
    NewsSearchResult,
    SearxngConfig,
    WatchedSymbol,
)

__all__ = [
    "DedupConfig",
    "DedupResult",
    "DedupedArticle",
    "DuplicateArticle",
    "DuplicateMatch",
    "NewsArticle",
    "NewsCollectionResult",
    "NewsDeduplicator",
    "NewsFingerprint",
    "NewsRepository",
    "NewsScheduler",
    "NewsSchedulerConfig",
    "NewsSearchResult",
    "NewsService",
    "SearxngClient",
    "SearxngConfig",
    "SearxngError",
    "WatchedSymbol",
]
