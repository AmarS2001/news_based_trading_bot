# Fincept Terminal: Implementing the News Service in Python

This document details how to implement the exact behavior of Fincept Terminal's C++ news subsystem in Python. We map Qt's asynchronous event-driven model to Python's `asyncio` paradigm using `aiohttp` for parallel fetching, `websockets` for streaming feed ingest, and standard library modules for parsing and enrichment.

---

## 1. Architectural Component Mapping

| Qt C++ Component | Python Equivalent | Purpose |
| :--- | :--- | :--- |
| `QNetworkAccessManager` | `aiohttp.ClientSession` | High-performance asynchronous HTTP connection pooling. |
| `QWebSocket` | `websockets.connect` | Asynchronous WebSocket connection and message loop. |
| `QXmlStreamReader` | `xml.etree.ElementTree` | Fast, incremental parsing of XML documents. |
| `CacheManager` | In-memory dict or `sqlite3` | Caching layer for parsed articles with a TTL expiration. |
| `EventBus` / `DataHub` | `asyncio.Queue` / Pub-Sub pattern | Event distribution to UI/analytics modules. |

---

## 2. Python Implementation (`news_service.py`)

Here is the complete implementation of the C++ parallel fetching, progressive yielding, text parsing, rules-based enrichment, caching, and WebSocket client in Python.

```python
import asyncio
import re
import time
import json
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Generator, Callable, Optional, Tuple
import aiohttp
import websockets

# Configuration constants matching C++
CACHE_TTL_SEC = 600  # 10 minutes
FEED_TIMEOUT_SEC = 5.0
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) FinceptTerminal/1.0"
COMMON_STOP_WORDS = {"THE", "FOR", "AND", "BUT", "NOT", "FROM", "WITH", "THIS", "THAT", "HAVE", "WILL", "BEEN", "THEY", "WERE", "SAID", "HAS", "ITS", "NEW", "ARE", "WAS"}

class NewsArticle:
    def __init__(self, feed_id: str, source: str, category: str, region: str, tier: int):
        self.id = f"{feed_id}-{int(time.time() * 1000)}"
        self.time = ""
        self.headline = ""
        self.summary = ""
        self.source = source
        self.region = region
        self.category = category
        self.link = ""
        self.sort_ts = 0
        self.tier = tier
        self.priority = "ROUTINE"
        self.sentiment = "NEUTRAL"
        self.impact = "LOW"
        self.tickers = []
        self.lang = "en"
        self.threat_level = "INFO"
        self.threat_category = "general"
        self.threat_confidence = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__


class NewsCache:
    def __init__(self):
        self._cache: Dict[str, Tuple[Any, float]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key in self._cache:
            value, expiry = self._cache[key]
            if time.time() < expiry:
                return value
            del self._cache[key]
        return None

    def put(self, key: str, value: Any, ttl: int):
        self._cache[key] = (value, time.time() + ttl)

    def clear(self):
        self._cache.clear()


class PythonNewsService:
    def __init__(self, feeds: List[Dict[str, Any]]):
        self.feeds = feeds
        self.cache = NewsCache()
        self.session: Optional[aiohttp.ClientSession] = None
        self.live_task: Optional[asyncio.Task] = None

    async def start(self):
        self.session = aiohttp.ClientSession(headers={"User-Agent": USER_AGENT})

    async def stop(self):
        if self.session:
            await self.session.close()
        if self.live_task:
            self.live_task.cancel()

    # ── HTML Tag Stripper ──────────────────────────────────────────────────
    @staticmethod
    def strip_html(html_str: str) -> str:
        clean_re = re.compile("<[^>]*>")
        text = re.sub(clean_re, "", html_str)
        return " ".join(text.split())

    # ── Language Detection Heuristic ───────────────────────────────────────
    @staticmethod
    def detect_language(text: str) -> str:
        cjk, cyrillic, arabic, devanagari = 0, 0, 0, 0
        for char in text:
            u = ord(char)
            if 0x4E00 <= u <= 0x9FFF:
                cjk += 1
            elif 0x3040 <= u <= 0x30FF:
                return "ja"  # Kana is definitely Japanese
            elif 0xAC00 <= u <= 0xD7AF:
                return "ko"  # Hangul is Korean
            elif 0x0400 <= u <= 0x04FF:
                cyrillic += 1
            elif 0x0600 <= u <= 0x06FF:
                arabic += 1
            elif 0x0900 <= u <= 0x097F:
                devanagari += 1

        total = len(text)
        if total == 0:
            return "en"
        if cjk * 10 > total:
            return "zh"
        if cyrillic * 10 > total:
            return "ru"
        if arabic * 10 > total:
            return "ar"
        if devanagari * 10 > total:
            return "hi"
        return "en"

    # ── Article Rules-Based Enrichment ─────────────────────────────────────
    def enrich_article(self, article: NewsArticle):
        combined = f"{article.headline} {article.summary}"
        text_lower = combined.lower()

        # 1. Priority Classification
        if "breaking" in text_lower or "alert" in text_lower:
            article.priority = "FLASH"
        elif "urgent" in text_lower or "emergency" in text_lower:
            article.priority = "URGENT"
        elif "announce" in text_lower or "report" in text_lower:
            article.priority = "BREAKING"

        # 2. Weighted Sentiment Analysis
        positives = {
            "surge": 3, "soar": 3, "skyrocket": 3, "breakthrough": 3, "boom": 3, "record high": 3,
            "rally": 2, "gain": 2, "rise": 2, "jump": 2, "climb": 2, "spike": 2, "rebound": 2,
            "boost": 2, "beat": 2, "exceed": 2, "upgrade": 2, "profit": 2, "growth": 2,
            "expand": 2, "recover": 2, "victory": 2, "ceasefire": 2, "treaty": 2, "reform": 2,
            "optimism": 2, "milestone": 2, "strong": 1, "robust": 1, "stellar": 1, "buy": 1,
            "positive": 1, "success": 1, "win": 1, "approval": 1, "deal": 1, "confidence": 1
        }
        negatives = {
            "crash": 3, "plunge": 3, "collapse": 3, "devastat": 3, "catastroph": 3, "invasion": 3,
            "war crime": 3, "nuclear": 3, "bankruptcy": 3, "meltdown": 3, "fall": 2, "drop": 2,
            "decline": 2, "tumble": 2, "slide": 2, "slump": 2, "miss": 2, "disappoint": 2,
            "fail": 2, "recession": 2, "crisis": 2, "conflict": 2, "attack": 2, "kill": 2,
            "sanction": 2, "tariff": 2, "escalat": 2, "layoff": 2, "downgrade": 2, "default": 2,
            "fraud": 2, "scandal": 2, "coup": 2, "protest": 2, "disaster": 2, "weak": 1,
            "loss": 1, "deficit": 1, "fear": 1, "risk": 1, "threat": 1, "warning": 1
        }

        pos_score = sum(positives[w] for w in positives if w in text_lower)
        neg_score = sum(negatives[w] for w in negatives if w in text_lower)
        net_score = pos_score - neg_score

        if net_score >= 1:
            article.sentiment = "BULLISH"
        elif net_score <= -1:
            article.sentiment = "BEARISH"

        # 3. Impact Matrix
        strength = abs(net_score)
        if article.priority in ("FLASH", "URGENT") or strength >= 6:
            article.impact = "HIGH"
        elif article.priority == "BREAKING" or strength >= 3:
            article.impact = "MEDIUM"

        # 4. Category Classification
        if any(w in text_lower for w in ["earnings", "quarterly results", "eps", "guidance"]):
            article.category = "EARNINGS"
        elif any(w in text_lower for w in ["crypto", "bitcoin", "ethereum", "blockchain"]):
            article.category = "CRYPTO"
        elif any(w in text_lower for w in ["missile", "troops", "pentagon", "military"]):
            article.category = "DEFENSE"
        elif any(w in text_lower for w in ["fed ", "federal reserve", "inflation", "gdp", "interest rate"]):
            article.category = "ECONOMIC"
        elif any(w in text_lower for w in ["s&p 500", "nasdaq", "dow jones", "stock market"]):
            article.category = "MARKETS"
        elif any(w in text_lower for w in ["energy", "crude", "opec", "natural gas", "oil price"]):
            article.category = "ENERGY"
        elif any(w in text_lower for w in ["tech", " ai ", "artificial intelligence", "semiconductor"]):
            article.category = "TECH"
        elif any(w in text_lower for w in ["nato", "ukraine", "russia", "china", "gaza", "geopolit"]):
            article.category = "GEOPOLITICS"

        # 5. Ticker Extraction
        tickers_found = set(re.findall(r"\b[A-Z]{2,5}\b", combined))
        article.tickers = list(tickers_found - COMMON_STOP_WORDS)[:5]

        # 6. Language Detection
        article.lang = self.detect_language(article.headline)

        # 7. Threat Classification
        self.classify_threat(article, text_lower)

    # ── Threat Assessment Helper ───────────────────────────────────────────
    @staticmethod
    def classify_threat(article: NewsArticle, text_lower: str):
        if any(w in text_lower for w in ["cyberattack", "ransomware", "security breach", "hackers"]):
            article.threat_level = "CRITICAL"
            article.threat_category = "cyber"
            article.threat_confidence = 0.85
        elif any(w in text_lower for w in ["escalat", "missile strike", "invasion", "warfare"]):
            article.threat_level = "HIGH"
            article.threat_category = "conflict"
            article.threat_confidence = 0.90
        elif any(w in text_lower for w in ["sanctions", "tariffs", "antitrust", "regulatory"]):
            article.threat_level = "MEDIUM"
            article.threat_category = "regulatory"
            article.threat_confidence = 0.70

    # ── XML RSS/Atom Parser ────────────────────────────────────────────────
    def parse_rss_xml(self, xml_data: bytes, feed: Dict[str, Any]) -> List[NewsArticle]:
        articles = []
        try:
            root = ET.fromstring(xml_data)
            # Find RSS items or Atom entries
            items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            
            for index, item in enumerate(items):
                art = NewsArticle(feed["id"], feed["source"], feed["category"], feed["region"], feed["tier"])
                
                # Title
                title_el = item.find("title") or item.find("{http://www.w3.org/2005/Atom}title")
                if title_el is not None and title_el.text:
                    art.headline = title_el.text.strip()[:200]

                # Link
                link_el = item.find("link") or item.find("{http://www.w3.org/2005/Atom}link")
                if link_el is not None:
                    art.link = (link_el.text or link_el.attrib.get("href", "")).strip()

                # Description / Summary
                desc_el = (item.find("description") or 
                           item.find("summary") or 
                           item.find("{http://www.w3.org/2005/Atom}summary") or 
                           item.find("{http://www.w3.org/2005/Atom}content"))
                if desc_el is not None and desc_el.text:
                    art.summary = self.strip_html(desc_el.text)[:300]

                # Date parsing
                date_el = (item.find("pubDate") or 
                           item.find("published") or 
                           item.find("{http://www.w3.org/2005/Atom}published") or 
                           item.find("{http://www.w3.org/2005/Atom}updated"))
                
                if date_el is not None and date_el.text:
                    art.time = date_el.text.strip()
                    art.sort_ts = int(time.time())  # Simplified: Use current ts or parse standard format
                else:
                    art.sort_ts = int(time.time())
                    art.time = time.strftime("%b %d, %H:%M")

                if not art.headline:
                    continue

                self.enrich_article(art)
                articles.append(art)
        except Exception as e:
            print(f"Error parsing XML for feed {feed['id']}: {e}")
        return articles

    # ── Concurrent HTTP Fetch Single Feed ──────────────────────────────────
    async def fetch_feed(self, feed: Dict[str, Any]) -> List[NewsArticle]:
        if not self.session:
            return []
        try:
            async with self.session.get(feed["url"], timeout=FEED_TIMEOUT_SEC) as response:
                if response.status == 200:
                    data = await response.read()
                    # Exclude HTML error pages
                    if b"<html" in data[:50].lower() or b"<!doctype html" in data[:50].lower():
                        return []
                    return self.parse_rss_xml(data, feed)
        except Exception as e:
            print(f"Feed {feed['id']} fetch failed: {e}")
        return []

    # ── Parallel Feed Fetching ─────────────────────────────────────────────
    async def fetch_all_news(self, force: bool = False) -> List[Dict[str, Any]]:
        cached = self.cache.get("news:articles")
        if cached and not force:
            return cached

        tasks = [self.fetch_feed(f) for f in self.feeds]
        results = await asyncio.gather(*tasks)

        all_articles: List[NewsArticle] = []
        for r in results:
            all_articles.extend(r)

        # Sort by timestamp descending
        all_articles.sort(key=lambda x: x.sort_ts, reverse=True)
        serialized = [a.to_dict() for a in all_articles]

        self.cache.put("news:articles", serialized, CACHE_TTL_SEC)
        return serialized

    # ── Progressive Feed Yielding (Generators) ─────────────────────────────
    async def fetch_all_news_progressive(self, force: bool = False) -> Generator[List[Dict[str, Any]], None, None]:
        cached = self.cache.get("news:articles")
        if cached and not force:
            yield cached
            return

        accumulated: List[NewsArticle] = []
        tasks = [self.fetch_feed(f) for f in self.feeds]

        # Process tasks as they complete
        for future in asyncio.as_completed(tasks):
            feed_articles = await future
            if feed_articles:
                accumulated.extend(feed_articles)
                accumulated.sort(key=lambda x: x.sort_ts, reverse=True)
                yield [a.to_dict() for a in accumulated]

        serialized = [a.to_dict() for a in accumulated]
        self.cache.put("news:articles", serialized, CACHE_TTL_SEC)

    # ── WebSocket Live Push Listener ───────────────────────────────────────
    async def connect_live_feed(self, ws_url: str):
        async def connection_loop():
            while True:
                try:
                    async with websockets.connect(ws_url) as ws:
                        print(f"WebSocket live feed connected to {ws_url}")
                        async for msg in ws:
                            payload = json.loads(msg)
                            art = NewsArticle(
                                feed_id=payload.get("feed_id", "live"),
                                source=payload.get("source", "Live Stream"),
                                category=payload.get("category", "MARKETS"),
                                region=payload.get("region", "GLOBAL"),
                                tier=payload.get("tier", 2)
                            )
                            art.headline = payload.get("headline", payload.get("title", ""))
                            art.summary = self.strip_html(payload.get("summary", payload.get("description", "")))
                            art.link = payload.get("link", payload.get("url", ""))
                            art.sort_ts = payload.get("timestamp", int(time.time()))
                            art.time = time.strftime("%b %d, %H:%M", time.localtime(art.sort_ts))

                            if not art.headline:
                                continue

                            self.enrich_article(art)
                            
                            # Update Cache List
                            current_cache = self.cache.get("news:articles") or []
                            current_cache.insert(0, art.to_dict())
                            self.cache.put("news:articles", current_cache, CACHE_TTL_SEC)
                            
                            print(f"New Live Article Pushed: {art.headline}")
                except Exception as e:
                    print(f"WebSocket disconnected ({e}). Reconnecting in 10s...")
                    await asyncio.sleep(10)

        self.live_task = asyncio.create_task(connection_loop())


# ── Example Execution ──
if __name__ == "__main__":
    sample_feeds = [
        {"id": "ap-top", "source": "AP", "url": "https://rsshub.app/apnews/topics/ap-top-news", "category": "GEOPOLITICS", "region": "GLOBAL", "tier": 1},
        {"id": "wsj-markets", "source": "WSJ", "url": "https://feeds.a.dj.com/rss/RSSMarketsMain.xml", "category": "MARKETS", "region": "US", "tier": 2},
        {"id": "bbc-world", "source": "BBC", "url": "http://feeds.bbci.co.uk/news/world/rss.xml", "category": "GEOPOLITICS", "region": "GLOBAL", "tier": 2}
    ]

    async def main():
        service = PythonNewsService(sample_feeds)
        await service.start()

        print("--- Testing Parallel Fetch ---")
        articles = await service.fetch_all_news()
        print(f"Total articles fetched: {len(articles)}")
        if articles:
            print(f"Latest: {articles[0]['headline']} | Source: {articles[0]['source']} | Sentiment: {articles[0]['sentiment']}")

        print("\n--- Testing Progressive Feed Yields ---")
        async for batch in service.fetch_all_news_progressive(force=True):
            print(f"Progressive Batch Update: {len(batch)} items in timeline...")

        await service.stop()

    asyncio.run(main())
```

---

## 3. Installation and Execution

To run this script:

1. **Install Dependencies:**
   ```bash
   pip install aiohttp websockets
   ```
2. **Execute Script:**
   ```bash
   python news_service.py
   ```
