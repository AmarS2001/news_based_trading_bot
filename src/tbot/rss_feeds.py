"""
tbot.rss_feeds – Fetch, parse, and store RSS feed items for Indian share
market news.

Supports conditional HTTP (ETag / Last-Modified), automatic pubdate
normalisation to IST, symbol-matching in headlines, and both static
(batch-poll) and dynamic (ticker-specific) feed workflows.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup
import feedparser
import httpx
import pytz

from tbot.config import (
    FEED_BY_ID,
    FEED_REGISTRY,
    FeedDef,
    HTTP_TIMEOUT,
    IST_TZ,
    USER_AGENT,
)
from tbot.db import Database

logger = logging.getLogger(__name__)

_IST = pytz.timezone(IST_TZ)

# ── Time-window shorthand parser ────────────────────────────────────────────

_TW_RE = re.compile(r"^(\d+)\s*([mhdw])$", re.IGNORECASE)

_TW_MULTIPLIERS: dict[str, int] = {
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 604800,
}


def _time_window_seconds(tw: str) -> int:
    """Convert a time-window shorthand like '1d', '6h', '2w' to seconds."""
    m = _TW_RE.match(tw.strip())
    if not m:
        return 86400  # default 1 day
    return int(m.group(1)) * _TW_MULTIPLIERS[m.group(2).lower()]


# ── Helpers ─────────────────────────────────────────────────────────────────


def _parse_pubdate(date_str: str) -> str:
    """Parse various RSS date formats and return an ISO-8601 string in IST.

    Handles RFC 822 / 2822, ISO 8601, and common variants.  Returns an
    empty string when parsing fails so callers never blow up.
    """
    if not date_str:
        return ""

    dt: datetime | None = None

    # 1. Try RFC 822 / 2822 via stdlib
    try:
        dt = parsedate_to_datetime(date_str)
    except Exception:
        pass

    # 2. Try ISO 8601 (Python 3.7+ fromisoformat)
    if dt is None:
        try:
            dt = datetime.fromisoformat(date_str)
        except Exception:
            pass

    # 3. Try feedparser's own date parser (struct_time tuple → datetime)
    if dt is None:
        try:
            parsed = feedparser._parse_date(date_str)  # type: ignore[attr-defined]
            if parsed:
                dt = datetime(*parsed[:6], tzinfo=timezone.utc)
        except Exception:
            pass

    # 4. Last resort: common strptime patterns
    if dt is None:
        for fmt in (
            "%a, %d %b %Y %H:%M:%S %z",
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%d %H:%M:%S",
            "%d %b %Y %H:%M:%S %z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%d-%b-%Y %H:%M:%S",
            "%d-%b-%Y",
        ):
            try:
                dt = datetime.strptime(date_str, fmt)
                break
            except ValueError:
                continue

    if dt is None:
        logger.debug("Failed to parse date string: %s", date_str)
        return ""

    # Ensure timezone-aware; treat naive as UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    # Convert to IST and return ISO-8601
    return dt.astimezone(_IST).isoformat()


_TRAILING_LTD_RE = re.compile(r"\s+(?:LIMITED|LTD\.?|LT|L)$", re.IGNORECASE)
_PREFIXED_TICKER_RE = re.compile(
    r"(?:\b(?:NSE|BSE)\s*:\s*|\$)([A-Z][A-Z0-9&]{1,19})\b|\b([A-Z][A-Z0-9&]{1,19})\.(?:NS|BO)\b",
    re.IGNORECASE,
)


def _clean_summary(text: str, max_chars: int = 800) -> str:
    """Strip HTML tags/entities and collapse whitespace in an RSS summary."""
    if not text:
        return ""
    cleaned = text
    if "<" in text and ">" in text:
        try:
            cleaned = BeautifulSoup(text, "lxml").get_text(" ", strip=True)
        except Exception:
            cleaned = re.sub(r"<[^>]+>", " ", text)
    cleaned = " ".join(cleaned.split())
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1].rstrip() + "…"
    return cleaned


def _build_symbol_matcher(
    db: Database, explicit_symbols: list[str] | None = None
) -> tuple[set[str], set[str], dict[str, str], re.Pattern[str] | None]:
    """Build generic, case-aware symbol & company-name matchers from DB equities.

    Uses Upstox instrument metadata directly:
    - ``instrument_type IN ('EQ', 'BE', 'SM')`` + Indian corporate equity ISIN
      prefixes (``INE*`` / ``IN9*``), which naturally excludes govt bonds, NCDs,
      and ETF/mutual-fund units (``INF*``) without hardcoded keyword lists.
    - ``short_name`` from ``raw_json`` (with fallback to ``name`` stripped of
      trailing NSE ``LIMITED``/``LTD``/``LT``/``L`` suffix) for company matching.
    """
    rows = db.execute(
        """SELECT tradingsymbol, name, raw_json
             FROM instruments
            WHERE segment = 'NSE_EQ'
              AND instrument_type IN ('EQ', 'BE', 'SM')
              AND (isin LIKE 'INE%' OR isin LIKE 'IN9%')"""
    )
    all_valid_syms: set[str] = set()
    bare_token_syms: set[str] = set()
    name_to_sym: dict[str, str] = {}

    for r in rows:
        sym = (r.get("tradingsymbol") or "").strip().upper()
        if not sym:
            continue
        all_valid_syms.add(sym)
        if len(sym) >= 3 and sym[0].isalpha():
            bare_token_syms.add(sym)

        short_name = ""
        raw_json = r.get("raw_json")
        if raw_json:
            try:
                short_name = (json.loads(raw_json).get("short_name") or "").strip()
            except (json.JSONDecodeError, TypeError, AttributeError):
                short_name = ""

        candidate = short_name or _TRAILING_LTD_RE.sub("", (r.get("name") or "").strip())
        stem = " ".join(re.sub(r"[^A-Z0-9& ]+", " ", candidate.upper()).split())
        if len(stem) >= 6:
            name_to_sym.setdefault(stem, sym)

    if explicit_symbols:
        for s in explicit_symbols:
            su = s.strip().upper()
            if su:
                all_valid_syms.add(su)
                if len(su) >= 3 and su[0].isalpha():
                    bare_token_syms.add(su)

    name_pattern: re.Pattern[str] | None = None
    if name_to_sym:
        ordered_names = sorted(name_to_sym.keys(), key=len, reverse=True)
        name_pattern = re.compile(
            r"\b(?:" + "|".join(re.escape(n) for n in ordered_names) + r")\b"
        )

    return all_valid_syms, bare_token_syms, name_to_sym, name_pattern


def _match_symbols_in_text(
    text: str,
    symbols: list[str] | set[str],
    matcher: tuple[set[str], set[str], dict[str, str], re.Pattern[str] | None] | None = None,
) -> str:
    """Match NSE symbols using original-case ticker tokens, prefixed tickers, and company names."""
    if not text:
        return ""

    matched: list[str] = []
    seen: set[str] = set()

    if matcher is not None:
        all_valid_syms, bare_token_syms, name_to_sym, name_pattern = matcher
        # 1. Exact ALL-CAPS bare ticker tokens in original text (e.g. HAL, PNB, MCX)
        for tok in re.findall(r"\b[A-Z][A-Z0-9&]{2,19}\b", text):
            if tok in bare_token_syms and tok not in seen:
                seen.add(tok)
                matched.append(tok)
        # 2. Explicit exchange/ticker references (e.g. NSE:IDEA, $TCS, HAL.NS)
        for m in _PREFIXED_TICKER_RE.finditer(text):
            tok = (m.group(1) or m.group(2)).upper()
            if tok in all_valid_syms and tok not in seen:
                seen.add(tok)
                matched.append(tok)
        # 3. Registered company names (case-insensitive)
        if name_pattern is not None:
            upper_text = text.upper()
            for m in name_pattern.finditer(upper_text):
                sym = name_to_sym.get(m.group(0))
                if sym and sym not in seen:
                    seen.add(sym)
                    matched.append(sym)
        return ",".join(sorted(matched))

    if not symbols:
        return ""

    upper_text = text.upper()
    tokens = set(re.findall(r"[A-Z0-9&]+", upper_text))
    for sym in symbols:
        su = sym.upper()
        if su in tokens and su not in seen:
            seen.add(su)
            matched.append(sym)
        elif not su.replace("&", "").isalnum():
            if re.search(r"\b" + re.escape(su) + r"\b", upper_text) and su not in seen:
                seen.add(su)
                matched.append(sym)
    return ",".join(matched)


def _make_guid(feed_id: str, link: str, title: str) -> str:
    """Generate a deterministic guid from feed_id + link + title."""
    raw = f"{feed_id}|{link}|{title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _ist_to_utc_iso(ist_iso: str) -> str:
    """Convert an ISO-8601 timestamp string to UTC ISO-8601."""
    if not ist_iso:
        return ""
    try:
        dt = datetime.fromisoformat(ist_iso)
        if dt.tzinfo is None:
            dt = _IST.localize(dt)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return ""


def _discover_feed_or_html_entries(
    html_text: str, base_url: str
) -> tuple[str | None, list[dict]]:
    """Inspect HTML for RSS/Atom alternate links, XML feed links, or article headlines."""
    soup = BeautifulSoup(html_text, "lxml")
    for link_tag in soup.find_all("link", rel=True):
        rels = [r.lower() for r in (link_tag.get("rel") or [])]
        ltype = (link_tag.get("type") or "").lower()
        href = (link_tag.get("href") or "").strip()
        if "alternate" in rels and href and ("rss" in ltype or "atom" in ltype or "xml" in ltype):
            return urljoin(base_url, href), []

    # Check for direct .xml / RSS anchor links (e.g. BSE RSS index page)
    xml_links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        lower_href = href.lower()
        if lower_href.endswith(".xml") or "/rss" in lower_href or "feed" in lower_href:
            if not lower_href.endswith(".html"):
                xml_links.append(urljoin(base_url, href))
    if xml_links:
        for preferred in ("announcements.xml", "notices.xml", "sensexrss.xml", "rss"):
            for candidate in xml_links:
                if preferred in candidate.lower():
                    return candidate, []
        return xml_links[0], []

    # Fallback: extract article-like anchor tags with meaningful titles
    entries: list[dict] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        title = " ".join(a.get_text(" ", strip=True).split())
        if len(title) < 25 or href.startswith("#") or href.startswith("javascript:"):
            continue
        full_url = urljoin(base_url, href)
        if full_url in seen:
            continue
        seen.add(full_url)
        entries.append({"title": title, "link": full_url, "summary": "", "published": ""})
        if len(entries) >= 25:
            break
    return None, entries


# ── Single-feed fetcher (internal) ──────────────────────────────────────────


async def _fetch_single_feed(
    client: httpx.AsyncClient,
    feed_def: FeedDef,
    stored_feed: dict | None,
    symbols: list[str] | None = None,
    matcher: tuple[set[str], dict[str, str], re.Pattern[str] | None] | None = None,
    semaphore: asyncio.Semaphore | None = None,
) -> tuple[dict, list[dict], tuple[str, str, str] | None]:
    """Fetch and parse one RSS feed concurrently without performing DB writes.

    Returns ``(result_summary, parsed_items, feed_state_update)`` where
    ``feed_state_update`` is ``(feed_id, new_etag, new_last_modified)`` (or
    ``(feed_id, stored_etag, stored_lm)`` on HTTP 304).
    """
    result: dict = {
        "feed_id": feed_def.feed_id,
        "skipped_304": False,
        "new_items": 0,
        "error": None,
    }

    urls_to_try = [feed_def.url_template, *feed_def.alt_urls]

    # -- Build conditional-GET headers -----------------------------------------
    headers: dict[str, str] = {}
    if stored_feed:
        if stored_feed.get("last_etag"):
            headers["If-None-Match"] = stored_feed["last_etag"]
        if stored_feed.get("last_modified"):
            headers["If-Modified-Since"] = stored_feed["last_modified"]

    async def _do_fetch() -> tuple[httpx.Response | None, str, str | None, bool]:
        resp_local: httpx.Response | None = None
        used = urls_to_try[0]
        err: str | None = None
        for candidate_url in urls_to_try:
            try:
                r = await client.get(candidate_url, headers=headers, timeout=HTTP_TIMEOUT)
                if r.status_code == 304:
                    return None, candidate_url, None, True
                if r.status_code < 400:
                    resp_local = r
                    used = candidate_url
                    break
                err = f"HTTP {r.status_code} for feed {feed_def.feed_id} ({candidate_url})"
            except Exception as exc:
                err = f"HTTP error for {feed_def.feed_id} ({candidate_url}): {exc}"
        return resp_local, used, err, False

    if semaphore is not None:
        async with semaphore:
            resp, used_url, last_err, is_304 = await _do_fetch()
    else:
        resp, used_url, last_err, is_304 = await _do_fetch()

    if is_304:
        result["skipped_304"] = True
        logger.debug("Feed %s returned 304 – skipped", feed_def.feed_id)
        return result, [], (
            feed_def.feed_id,
            stored_feed.get("last_etag", "") if stored_feed else "",
            stored_feed.get("last_modified", "") if stored_feed else "",
        )

    if resp is None:
        result["error"] = last_err or f"Failed to fetch {feed_def.feed_id}"
        logger.warning(result["error"])
        return result, [], None

    # -- Parse feed (with HTML discovery/extraction fallback) ------------------
    feed = feedparser.parse(resp.text)
    raw_entries = list(feed.entries)
    if feed.bozo and not raw_entries:
        content_type = resp.headers.get("content-type", "").lower()
        if "html" in content_type or "<html" in resp.text[:500].lower():
            discovered_url, html_entries = _discover_feed_or_html_entries(resp.text, used_url)
            if discovered_url:
                try:
                    sub_resp = await client.get(discovered_url, timeout=HTTP_TIMEOUT)
                    if sub_resp.status_code < 400:
                        sub_feed = feedparser.parse(sub_resp.text)
                        raw_entries = list(sub_feed.entries)
                except Exception as exc:
                    logger.debug("Discovered feed fetch failed for %s: %s", feed_def.feed_id, exc)
            if not raw_entries and html_entries:
                raw_entries = html_entries
                logger.info("Feed %s (%s): HTML fallback extracted %d links", feed_def.feed_id, feed_def.name, len(raw_entries))
        if not raw_entries:
            result["error"] = f"Feed parse error for {feed_def.feed_id}: {feed.bozo_exception}"
            logger.warning(result["error"])
            return result, [], None

    items: list[dict] = []
    sym_arg = symbols or []
    for entry in raw_entries:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        raw_summary = (
            entry.get("summary")
            or entry.get("description")
            or ""
        ).strip()
        summary = _clean_summary(raw_summary, max_chars=800)
        guid = (entry.get("id") or entry.get("guid") or "").strip()
        if not guid:
            guid = _make_guid(feed_def.feed_id, link, title)

        pub_raw = (
            entry.get("published")
            or entry.get("updated")
            or entry.get("created")
            or ""
        )
        published_at = _parse_pubdate(pub_raw)

        matched = _match_symbols_in_text(f"{title} {summary}", sym_arg, matcher=matcher)

        items.append(
            {
                "feed_id": feed_def.feed_id,
                "guid": guid,
                "title": title,
                "summary": summary,
                "link": link,
                "published_at": published_at,
                "matched_symbols": matched,
            }
        )

    result["new_items"] = len(items)
    new_etag = resp.headers.get("ETag", "")
    new_lm = resp.headers.get("Last-Modified", "")
    logger.info(
        "Feed %s (%s): parsed %d items", feed_def.feed_id, feed_def.name, len(items)
    )
    return result, items, (feed_def.feed_id, new_etag, new_lm)


# ── Public API ──────────────────────────────────────────────────────────────


async def poll_rss_feeds(
    db: Database,
    tiers: list[int] | None = None,
    feed_ids: list[str] | None = None,
    symbols: list[str] | None = None,
    max_concurrency: int = 8,
) -> dict:
    """Poll RSS feeds concurrently and persist new items.

    Parameters
    ----------
    db:
        The ``Database`` instance.
    tiers:
        Tier numbers to include (default ``[1, 2]``).  Ignored when
        *feed_ids* is provided.
    feed_ids:
        Explicit list of feed IDs to poll.  When set, *tiers* is ignored.
    symbols:
        Optional list of NSE symbols used for auto-tagging news items
        against headlines. When omitted, builds a fast matcher from all
        cached ``NSE_EQ`` instruments in SQLite.
    max_concurrency:
        Max concurrent HTTP requests (default 8).

    Returns
    -------
    dict
        Summary with keys ``feeds_polled``, ``feeds_skipped_304``,
        ``new_items``, and ``errors``.
    """
    if tiers is None:
        tiers = [1, 2]

    # Resolve which feeds to poll
    if feed_ids:
        feeds_to_poll: list[FeedDef] = [
            FEED_BY_ID[fid] for fid in feed_ids if fid in FEED_BY_ID
        ]
    else:
        feeds_to_poll = [
            f for f in FEED_REGISTRY
            if f.tier in tiers and f.feed_type == "static"
        ]

    if not feeds_to_poll:
        logger.info("No feeds matched the requested tiers/feed_ids")
        return {
            "feeds_polled": 0,
            "feeds_skipped_304": 0,
            "new_items": 0,
            "errors": [],
        }

    # Pre-load stored feed metadata & build fast symbol/company matcher once
    stored_rows = db.execute(
        "SELECT feed_id, last_etag, last_modified FROM rss_feeds"
    )
    stored_map: dict[str, dict] = {r["feed_id"]: r for r in stored_rows}
    matcher = _build_symbol_matcher(db, explicit_symbols=symbols)

    summary: dict = {
        "feeds_polled": 0,
        "feeds_skipped_304": 0,
        "new_items": 0,
        "errors": [],
    }

    sem = asyncio.Semaphore(max(1, max_concurrency))
    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=HTTP_TIMEOUT,
    ) as client:
        tasks = [
            _fetch_single_feed(
                client,
                feed_def,
                stored_map.get(feed_def.feed_id),
                symbols=symbols,
                matcher=matcher,
                semaphore=sem,
            )
            for feed_def in feeds_to_poll
        ]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

    all_items: list[dict] = []
    feed_updates: list[tuple[str, str, str]] = []
    for feed_def, outcome in zip(feeds_to_poll, outcomes):
        summary["feeds_polled"] += 1
        if isinstance(outcome, BaseException):
            err = f"Unexpected error polling {feed_def.feed_id}: {outcome}"
            logger.warning(err)
            summary["errors"].append(err)
            continue
        res, items, feed_upd = outcome
        if res["skipped_304"]:
            summary["feeds_skipped_304"] += 1
        summary["new_items"] += res["new_items"]
        if res["error"]:
            summary["errors"].append(res["error"])
        if items:
            all_items.extend(items)
        if feed_upd is not None:
            feed_updates.append(feed_upd)

    if all_items:
        db.upsert_news(all_items)
    if feed_updates:
        db.execute_many(
            """UPDATE rss_feeds
                  SET last_etag = ?, last_modified = ?, last_polled_at = datetime('now')
                WHERE feed_id = ?""",
            [(etag, lm, fid) for fid, etag, lm in feed_updates],
        )

    logger.info(
        "poll_rss_feeds complete: polled=%d, skipped_304=%d, new=%d, errors=%d",
        summary["feeds_polled"],
        summary["feeds_skipped_304"],
        summary["new_items"],
        len(summary["errors"]),
    )
    return summary


def _entries_to_items(
    entries: list,
    feed_def: FeedDef,
    symbols: list[str],
    summary_max_chars: int = 400,
) -> list[dict]:
    """Normalize feedparser entries into tbot news item dicts."""
    out: list[dict] = []
    for entry in entries:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        raw_summary = (entry.get("summary") or entry.get("description") or "").strip()
        summary = _clean_summary(raw_summary, max_chars=summary_max_chars)
        guid = (entry.get("id") or "").strip() or _make_guid(
            feed_def.feed_id, link, title
        )
        pub_raw = entry.get("published") or entry.get("updated") or ""
        published_at = _parse_pubdate(pub_raw)
        matched = _match_symbols_in_text(f"{title} {summary}", symbols)
        out.append(
            {
                "feed_id": feed_def.feed_id,
                "guid": guid,
                "title": title,
                "link": link,
                "summary": summary,
                "published_at": published_at,
                "published_at_utc": _ist_to_utc_iso(published_at),
                "source_name": feed_def.name,
                "matched_symbols": matched,
            }
        )
    return out


async def fetch_ticker_news(
    db: Database,
    symbols: list[str],
    query_keywords: list[str] | None = None,
    time_window: str = "1d",
    include_nse_filings: bool = False,
    max_items: int = 50,
    summary_max_chars: int = 300,
) -> list[dict]:
    """Fetch news for specific NSE tickers concurrently from dynamic feeds + cache.

    Parameters
    ----------
    db:
        The ``Database`` instance.
    symbols:
        NSE trading symbols, e.g. ``["RELIANCE", "HDFCBANK"]``.
    query_keywords:
        Extra keywords appended to the Google News query.
    time_window:
        Recency filter, e.g. ``"1d"``, ``"6h"``, ``"7d"``.
    include_nse_filings:
        When ``True``, also queries NSE Corporate Announcements (``IN-RSS-03``).
        Defaults to ``False`` to keep latency ~1-2s instead of 15-25s.
    max_items:
        Maximum items returned (default 50).
    summary_max_chars:
        Maximum plain-text characters per summary (default 300; 0 = unlimited).
    """
    if not symbols:
        return []

    all_items: list[dict] = []
    cutoff_dt = datetime.now(_IST) - timedelta(seconds=_time_window_seconds(time_window))
    cutoff_iso = cutoff_dt.isoformat()

    # ── 1. Dynamic feeds (fetched concurrently) ─────────────────────────
    google_def = FEED_BY_ID.get("IN-RSS-05")
    yahoo_def = FEED_BY_ID.get("IN-RSS-06")
    nse_def = FEED_BY_ID.get("IN-RSS-03") if include_nse_filings else None

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        timeout=HTTP_TIMEOUT,
    ) as client:

        async def _fetch_google() -> list[dict]:
            if not google_def:
                return []
            or_expr = "(" + " OR ".join(symbols) + ")" if len(symbols) > 1 else symbols[0]
            query_parts = [or_expr, "NSE"]
            if query_keywords:
                query_parts.extend(query_keywords)
            query_parts.append(f"when:{time_window}")
            url = google_def.url_template.replace("{QUERY}", quote_plus(" ".join(query_parts)))
            try:
                resp = await client.get(url, timeout=HTTP_TIMEOUT)
                if resp.status_code == 200:
                    feed = feedparser.parse(resp.text)
                    return _entries_to_items(feed.entries, google_def, symbols, summary_max_chars=summary_max_chars)
                logger.warning("Google News returned HTTP %d for symbols %s", resp.status_code, symbols)
            except Exception as exc:
                logger.warning("Google News fetch failed: %s", exc)
            return []

        async def _fetch_yahoo() -> list[dict]:
            if not yahoo_def:
                return []
            tickers_str = ",".join(f"{s}.NS" for s in symbols)
            url = yahoo_def.url_template.replace("{TICKERS}", tickers_str)
            try:
                resp = await client.get(url, timeout=HTTP_TIMEOUT)
                if resp.status_code == 200:
                    feed = feedparser.parse(resp.text)
                    return _entries_to_items(feed.entries, yahoo_def, symbols, summary_max_chars=summary_max_chars)
                logger.warning("Yahoo Finance returned HTTP %d for tickers %s", resp.status_code, tickers_str)
            except Exception as exc:
                logger.warning("Yahoo Finance fetch failed: %s", exc)
            return []

        async def _fetch_nse() -> list[dict]:
            if not nse_def:
                return []
            nse_items: list[dict] = []
            try:
                nse_headers = {
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "en-IN,en;q=0.9",
                    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
                }
                await client.get("https://www.nseindia.com", headers=nse_headers, timeout=10)

                async def _one_nse(sym: str) -> list[dict]:
                    rows_out: list[dict] = []
                    nse_api = f"https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={quote_plus(sym)}"
                    r = await client.get(nse_api, headers=nse_headers, timeout=10)
                    if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
                        data = r.json()
                        if isinstance(data, list):
                            for row in data[:10]:
                                subj = (row.get("desc") or row.get("subject") or "").strip()
                                sm_text = _clean_summary((row.get("attchmntText") or "").strip(), max_chars=summary_max_chars)
                                title = f"[{sym}] {subj}" if subj else f"[{sym}] Corporate Filing"
                                att_file = (row.get("attchmntFile") or "").strip()
                                link = att_file or nse_def.url_template.replace("{SYMBOL}", quote_plus(sym))
                                pub_raw = row.get("an_dt") or row.get("dt") or ""
                                published_at = _parse_pubdate(pub_raw)
                                guid = _make_guid(nse_def.feed_id, link, title + pub_raw)
                                rows_out.append({
                                    "feed_id": nse_def.feed_id,
                                    "guid": guid,
                                    "title": title,
                                    "link": link,
                                    "summary": sm_text,
                                    "published_at": published_at,
                                    "published_at_utc": _ist_to_utc_iso(published_at),
                                    "source_name": nse_def.name,
                                    "matched_symbols": sym,
                                })
                    return rows_out

                nse_batches = await asyncio.gather(*[_one_nse(sym) for sym in symbols[:5]], return_exceptions=True)
                for b in nse_batches:
                    if isinstance(b, list):
                        nse_items.extend(b)
            except Exception as exc:
                logger.debug("NSE announcements fetch skipped cleanly: %s", exc)
            return nse_items

        dynamic_batches = await asyncio.gather(_fetch_google(), _fetch_yahoo(), _fetch_nse())
        for batch in dynamic_batches:
            all_items.extend(batch)

    # Persist dynamic-feed items into the DB for future cache lookups
    db_items = [
        {k: v for k, v in item.items() if k not in ("source_name", "published_at_utc")}
        for item in all_items
    ]
    if db_items:
        db.upsert_news(db_items)

    # ── 2. Local cache search ───────────────────────────────────────────
    like_clauses: list[str] = []
    params: list[str] = []
    for sym in symbols:
        like_clauses.append("(matched_symbols LIKE ? OR title LIKE ?)")
        params.extend([f"%{sym}%", f"%{sym}%"])

    where_symbols = " OR ".join(like_clauses)
    sql = f"""
        SELECT feed_id, guid, title, summary, link, published_at, matched_symbols
          FROM news_items
         WHERE ({where_symbols})
           AND published_at >= ?
         ORDER BY published_at DESC
         LIMIT 500
    """
    params.append(cutoff_iso)

    try:
        cached_rows = db.execute(sql, tuple(params))
    except Exception as exc:
        logger.warning("Cache query failed: %s", exc)
        cached_rows = []

    for row in cached_rows:
        fdef = FEED_BY_ID.get(row["feed_id"])
        pub_ist = row.get("published_at", "")
        all_items.append(
            {
                "feed_id": row["feed_id"],
                "guid": row["guid"],
                "title": row["title"],
                "link": row["link"],
                "summary": _clean_summary(row.get("summary", ""), max_chars=summary_max_chars),
                "published_at": pub_ist,
                "published_at_utc": _ist_to_utc_iso(pub_ist),
                "source_name": fdef.name if fdef else row["feed_id"],
                "matched_symbols": row.get("matched_symbols", ""),
            }
        )

    # ── 3. Deduplicate by guid ──────────────────────────────────────────
    seen_guids: set[str] = set()
    deduped: list[dict] = []
    for item in all_items:
        g = item["guid"]
        if g not in seen_guids:
            seen_guids.add(g)
            deduped.append(item)

    # ── 4. Time-window filter ───────────────────────────────────────────
    filtered: list[dict] = []
    for item in deduped:
        pub = item.get("published_at", "")
        if not pub:
            if include_nse_filings:
                filtered.append(item)
            continue
        if pub >= cutoff_iso:
            filtered.append(item)

    # ── 5. Sort by published_at DESC & cap ──────────────────────────────
    filtered.sort(key=lambda x: x.get("published_at", ""), reverse=True)
    if max_items > 0 and len(filtered) > max_items:
        filtered = filtered[:max_items]

    logger.info(
        "fetch_ticker_news: symbols=%s, dynamic=%d, cached=%d, final=%d",
        symbols,
        len(all_items) - len(cached_rows),
        len(cached_rows),
        len(filtered),
    )
    return filtered


def get_fresh_market_news(
    db: Database,
    since_hours: int = 48,
    tiers: list[int] | None = None,
    symbols: list[str] | None = None,
    limit: int = 60,
    summary_max_chars: int = 240,
    exclude_undated: bool = True,
) -> list[dict]:
    """Return a clean, deduplicated digest of recent market news from SQLite.

    Strips HTML bloat and avoids file spills so the LLM can scan the latest
    market catalysts in a single compact tool call.
    """
    cutoff_dt = datetime.now(_IST) - timedelta(hours=max(1, since_hours))
    cutoff_iso = cutoff_dt.isoformat()

    conditions: list[str] = []
    params: list[object] = []

    if exclude_undated:
        conditions.append("n.published_at >= ?")
        params.append(cutoff_iso)
    else:
        conditions.append("(n.published_at >= ? OR n.published_at = '')")
        params.append(cutoff_iso)

    if tiers:
        placeholders = ",".join("?" for _ in tiers)
        conditions.append(f"r.tier IN ({placeholders})")
        params.extend(tiers)

    if symbols:
        sym_clauses: list[str] = []
        for s in symbols:
            su = s.strip().upper()
            if su:
                sym_clauses.append("(n.matched_symbols LIKE ? OR UPPER(n.title) LIKE ?)")
                params.extend([f"%{su}%", f"%{su}%"])
        if sym_clauses:
            conditions.append("(" + " OR ".join(sym_clauses) + ")")

    where_sql = " AND ".join(conditions) if conditions else "1=1"
    fetch_limit = min(500, max(limit * 2, limit))
    sql = f"""
        SELECT n.feed_id, r.name AS source_name, r.tier, n.published_at,
               n.matched_symbols, n.title, n.summary, n.link
          FROM news_items n
          LEFT JOIN rss_feeds r ON n.feed_id = r.feed_id
         WHERE {where_sql}
         ORDER BY n.published_at DESC
         LIMIT ?
    """
    params.append(fetch_limit)
    rows = db.execute(sql, tuple(params))

    seen_titles: set[str] = set()
    digest: list[dict] = []
    for row in rows:
        title = (row.get("title") or "").strip()
        norm_title = title.lower()
        if norm_title in seen_titles:
            continue
        seen_titles.add(norm_title)
        digest.append({
            "feed_id": row["feed_id"],
            "tier": row.get("tier"),
            "source_name": row.get("source_name") or row["feed_id"],
            "published_at": row.get("published_at", ""),
            "matched_symbols": row.get("matched_symbols", ""),
            "title": title,
            "summary": _clean_summary(row.get("summary", ""), max_chars=summary_max_chars),
            "link": row.get("link", ""),
        })
        if len(digest) >= limit:
            break
    return digest
