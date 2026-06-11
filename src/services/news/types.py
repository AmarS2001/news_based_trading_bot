from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DuplicateReason = Literal["url", "content", "near_duplicate"]


class SearxngConfig(BaseModel):
    """Connection + default query options for the SearXNG backend."""

    model_config = ConfigDict(frozen=True)

    base_url: str = "http://localhost:8080"
    timeout_seconds: float = 15.0
    categories: str = "news"
    language: str = "en"
    time_range: str | None = None  # one of: day, week, month, year, or None


class NewsArticle(BaseModel):
    """A single normalized news result from SearXNG."""

    model_config = ConfigDict(frozen=True)

    title: str
    url: str
    content: str = ""
    engine: str | None = None
    published_at: str | None = None
    thumbnail: str | None = None


class NewsSearchResult(BaseModel):
    """Normalized response for one SearXNG query."""

    model_config = ConfigDict(frozen=True)

    query: str
    number_of_results: int = 0
    articles: list[NewsArticle] = Field(default_factory=list)


class DedupConfig(BaseModel):
    """Tuning for near-duplicate detection."""

    model_config = ConfigDict(frozen=True)

    # Estimated Jaccard similarity (0-1) above which two stories are "the same".
    # 0.7 reliably catches reworded versions of the same story.
    similarity_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    # Number of MinHash permutations; higher = more accurate, larger signature.
    minhash_permutations: int = Field(default=128, ge=16, le=512)
    # Word n-gram size for features. 1 (bag of words) is robust for short snippets.
    shingle_size: int = Field(default=1, ge=1)


class NewsFingerprint(BaseModel):
    """Stable identity of an article, used to detect duplicates before insert.

    Persist these columns alongside the article so future runs can compare
    new candidates against what is already stored (scoped per symbol).
    The MinHash signature is a fuzzy fingerprint: similar stories share many
    of its slots, letting us estimate Jaccard similarity cheaply.
    """

    model_config = ConfigDict(frozen=True)

    url_hash: str  # sha256 of the normalized URL (exact-dup)
    content_hash: str  # sha256 of normalized title+content (exact content-dup)
    minhash: tuple[int, ...]  # MinHash signature of title+content (fuzzy near-dup)
    normalized_title: str


class DuplicateMatch(BaseModel):
    """Why a candidate was considered a duplicate."""

    model_config = ConfigDict(frozen=True)

    reason: DuplicateReason
    similarity: float  # estimated Jaccard (1.0 for exact url/content matches)


class DedupedArticle(BaseModel):
    """A kept article paired with its computed fingerprint."""

    model_config = ConfigDict(frozen=True)

    article: NewsArticle
    fingerprint: NewsFingerprint


class DuplicateArticle(BaseModel):
    """A dropped article and the reason it was a duplicate."""

    model_config = ConfigDict(frozen=True)

    article: NewsArticle
    match: DuplicateMatch


class DedupResult(BaseModel):
    """Outcome of deduplicating a batch against existing fingerprints."""

    model_config = ConfigDict(frozen=True)

    unique: list[DedupedArticle] = Field(default_factory=list)
    duplicates: list[DuplicateArticle] = Field(default_factory=list)

    @property
    def unique_count(self) -> int:
        return len(self.unique)

    @property
    def duplicate_count(self) -> int:
        return len(self.duplicates)


class WatchedSymbol(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    requested_by: str | None = None
    channel_id: str | None = None
    guild_id: str | None = None
    is_active: bool = True
    created_at: str | None = None


class NewsCollectionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    fetched: int
    unique: int
    duplicates: int
    inserted: int


class NewsSchedulerConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    cron: str = "* * * * *"  # every minute
    time_range: str | None = "week"
    dedup_lookback_days: int = Field(default=30, ge=1)
