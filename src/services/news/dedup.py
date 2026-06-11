from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from services.news.types import (
    DedupConfig,
    DedupedArticle,
    DedupResult,
    DuplicateArticle,
    DuplicateMatch,
    NewsArticle,
    NewsFingerprint,
)

_HASH_BITS = 64
_HASH_MASK = (1 << _HASH_BITS) - 1
# Odd 64-bit constant (golden ratio) used to derive independent hash permutations.
_MINHASH_SALT = 0x9E3779B97F4A7C15
_WORD_RE = re.compile(r"[a-z0-9]+")
_TAG_RE = re.compile(r"<[^>]+>")
_DEFAULT_PORTS = {"http": 80, "https": 443}

# Common tracking/analytics query params that do not change article identity.
_TRACKING_PARAMS = frozenset(
    {
        "fbclid",
        "gclid",
        "gclsrc",
        "dclid",
        "msclkid",
        "yclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "ref",
        "ref_src",
        "referrer",
        "spm",
        "cmpid",
        "campaign",
        "_hsenc",
        "_hsmi",
        "vero_id",
        "wt_mc",
    }
)
_TRACKING_PREFIXES = ("utm_",)


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in _TRACKING_PARAMS or lowered.startswith(_TRACKING_PREFIXES)


def normalize_url(url: str) -> str:
    """Canonicalize a URL so trivial variants map to the same string.

    Lowercases scheme/host, drops `www.`, removes default ports, strips
    tracking params and fragments, and sorts the remaining query.
    """
    raw = (url or "").strip()
    if not raw:
        return ""

    parts = urlsplit(raw)
    scheme = (parts.scheme or "https").lower()

    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    netloc = host
    port = parts.port
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{port}"

    path = parts.path.rstrip("/") or "/"

    kept = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if not _is_tracking_param(key)
    ]
    kept.sort()
    query = urlencode(kept)

    return urlunsplit((scheme, netloc, path, query, ""))


def normalize_text(text: str) -> str:
    """Lowercase, strip HTML, and collapse to alphanumeric word tokens."""
    stripped = _TAG_RE.sub(" ", text or "")
    return " ".join(_WORD_RE.findall(stripped.lower()))


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _feature_hash(token: str) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def _shingles(tokens: Sequence[str], size: int) -> list[str]:
    if size <= 1 or len(tokens) < size:
        return list(tokens)
    return [" ".join(tokens[i : i + size]) for i in range(len(tokens) - size + 1)]


def minhash(features: Iterable[str], permutations: int) -> tuple[int, ...]:
    """Compute a MinHash signature over a set of features.

    Each permutation is a cheap XOR-based hash family; the per-permutation
    minimum approximates set membership so two similar feature sets share
    many signature slots. Comparing slots estimates Jaccard similarity.
    """
    hashed = {_feature_hash(feature) for feature in features}
    if not hashed:
        hashed = {0}

    signature: list[int] = []
    for index in range(permutations):
        salt = (index * _MINHASH_SALT + 0x12345) & _HASH_MASK
        signature.append(min((value ^ salt) for value in hashed))
    return tuple(signature)


def estimated_jaccard(left: tuple[int, ...], right: tuple[int, ...]) -> float:
    """Estimate Jaccard similarity from two MinHash signatures (0.0-1.0)."""
    if not left or not right or len(left) != len(right):
        return 0.0
    matches = sum(1 for a, b in zip(left, right) if a == b)
    return matches / len(left)


class NewsDeduplicator:
    """Detects exact and near-duplicate news articles.

    Pure, stateless logic: the caller supplies the existing fingerprints
    (e.g. loaded from SQLite per symbol) and stores the ones returned as
    unique. No I/O happens here, which keeps it fast and testable.
    """

    def __init__(self, config: DedupConfig | None = None) -> None:
        self._config = config or DedupConfig()

    def fingerprint(self, article: NewsArticle) -> NewsFingerprint:
        url_norm = normalize_url(article.url)
        title_norm = normalize_text(article.title)
        content_norm = normalize_text(article.content)

        combined = f"{title_norm} {content_norm}".strip() or title_norm or url_norm
        tokens = combined.split()
        features = _shingles(tokens, self._config.shingle_size)

        url_basis = url_norm or (article.url or "").strip()
        return NewsFingerprint(
            url_hash=_sha256(url_basis),
            content_hash=_sha256(combined),
            minhash=minhash(features, self._config.minhash_permutations),
            normalized_title=title_norm,
        )

    def find_duplicate(
        self,
        candidate: NewsFingerprint,
        existing: Iterable[NewsFingerprint],
    ) -> DuplicateMatch | None:
        threshold = self._config.similarity_threshold
        best: DuplicateMatch | None = None

        for other in existing:
            if candidate.url_hash == other.url_hash:
                return DuplicateMatch(reason="url", similarity=1.0)
            if candidate.content_hash == other.content_hash:
                return DuplicateMatch(reason="content", similarity=1.0)

            similarity = estimated_jaccard(candidate.minhash, other.minhash)
            if similarity >= threshold and (
                best is None or similarity > best.similarity
            ):
                best = DuplicateMatch(reason="near_duplicate", similarity=similarity)

        return best

    def deduplicate(
        self,
        articles: Iterable[NewsArticle],
        existing: Iterable[NewsFingerprint] = (),
    ) -> DedupResult:
        """Filter a batch against existing fingerprints and itself.

        Also collapses near-duplicates *within* the same batch, since one
        search often returns the same story from multiple engines.
        """
        seen: list[NewsFingerprint] = list(existing)
        unique: list[DedupedArticle] = []
        duplicates: list[DuplicateArticle] = []

        for article in articles:
            candidate = self.fingerprint(article)
            match = self.find_duplicate(candidate, seen)
            if match is None:
                unique.append(DedupedArticle(article=article, fingerprint=candidate))
                seen.append(candidate)
            else:
                duplicates.append(DuplicateArticle(article=article, match=match))

        return DedupResult(unique=unique, duplicates=duplicates)
