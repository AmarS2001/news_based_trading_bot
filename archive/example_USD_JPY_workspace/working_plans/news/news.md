# Fincept Terminal News Subsystem Overview

The **News Subsystem** in Fincept Terminal is an asynchronous, high-performance C++ module built using Qt. It is designed to handle high-frequency RSS/Atom feed fetching, parallel download queues, progressive UI streaming, rules-based real-time enrichment (sentiment, category, priority, and threat classification), cache serialization, database overlays, and real-time WebSocket pushes.

---

## 1. Directory Structure and Component Mapping

The news service files are located under `fincept-qt/src/services/news/` and are organized as follows:

| File Name | Purpose | Key Responsibilities |
| :--- | :--- | :--- |
| [`NewsService.h`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService.h) | Primary Declarations | Defines the `NewsArticle`, `SentimentAnalysis`, `ThreatClassification`, and `RSSFeed` structures; declares the `NewsService` class. |
| [`NewsService.cpp`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService.cpp) | Core Service & Networking | Manages the `QNetworkAccessManager` lifecycle, periodic timers, caching lookups, and parallel/progressive download logic. |
| [`NewsService_Feeds.cpp`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService_Feeds.cpp) | Static Catalog & Database Overlay | Defines the hardcoded catalog of 80+ RSS feeds (Tiers 1–4) and processes database overlays for user-edited/added feeds. |
| [`NewsService_Parsing.cpp`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService_Parsing.cpp) | XML Parsing & Enrichment | Parses RSS/Atom XML payloads with `QXmlStreamReader`, strips HTML, and executes rules-based enrichment. |
| [`NewsService_Classification.cpp`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService_Classification.cpp) | Threat & Credibility Scoring | Classifies categories into specific threat levels and checks publisher credibility flags. |
| [`NewsService_LiveFeed.cpp`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsService_LiveFeed.cpp) | WebSocket Push Connection | Establishes a persistent `QWebSocket` to the API gateway for sub-second live breaking news. |
| [`NewsClusterService.h`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsClusterService.h) / `.cpp` | Article Clustering | Merges duplicate articles from different sources into single timeline "clusters". |
| [`NewsMonitorService.h`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsMonitorService.h) / `.cpp` | Keyword Monitoring | Matches incoming articles against user-defined alert keywords in real-time. |
| [`NewsNlpService.h`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsNlpService.h) / `.cpp` | Natural Language Processing | Orchestrates Python sub-processes for NER, Geolocation, and AI summarization of stories. |
| [`NewsCorrelationService.h`](file:///c:/Users/vinay/Desktop/FinceptTerminal/fincept-qt/src/services/news/NewsCorrelationService.h) / `.cpp` | Asset Correlations | Correlates incoming news headlines with active tickers to analyze market impact. |

---

## 2. Core Service Flow

The system runs on three concurrent ingest paths:
1. **Parallel Fetch (`fetch_all_news`):** Parallel downloads of all feeds, completing when the last feed finishes. Emits the final result.
2. **Progressive Fetch (`fetch_all_news_progressive`):** Streams partial batches to the UI as soon as individual fast feeds (e.g., AP, Reuters, BBC) resolve, reducing perceived latency.
3. **Real-time Push (`connect_live_feed`):** Listens to a WebSocket stream and prepends newly pushed articles to the UI and Cache.

### News Flow Graph

```mermaid
graph TD
    A[Trigger Fetch / WebSocket Msg] --> B{Inbound Path}
    
    %% Path 1: Standard / Progressive RSS Ingest
    B -->|RSS/Atom Poller| C[QNetworkAccessManager GET Feeds]
    C -->|Parallel XML Stream| D[parse_rss_xml]
    D -->|Discard HTML| E[strip_html]
    E --> F[enrich_article Pipeline]

    %% Path 2: Real-time WebSocket
    B -->|WebSocket Push| G[QWebSocket Msg Received]
    G -->|Parse JSON payload| H[Extract Fields]
    H --> F

    %% Enrichment Pipeline Detail
    subgraph Enrichment Pipeline
        F --> F1[Priority: FLASH / URGENT / BREAKING]
        F1 --> F2[Sentiment: Pos vs. Neg Word Weighting]
        F2 --> F3[Category Classifier: Markets, Tech, etc.]
        F3 --> F4[Ticker Extractor: UPPERCASE 2-5 letter regex]
        F4 --> F5[Language Detector: Unicode Script Heuristic]
        F5 --> F6[Threat Classifier & Source Credibility]
    end

    %% Storage & Dispatch
    F6 --> I[Merge & Deduplicate: NewsClusterService]
    I --> J[Serialize to Cache: CacheManager]
    I --> K[Publish to DataHub & EventBus]
    
    %% UI Rendering
    K --> L[NewsScreen / NewsWidget]
    L --> L1[Command Bar Filters]
    L --> L2[Live Ticker Strip]
    L --> L3[Intel/NER Side Drawer]
```

---

## 3. Important Functions Breakdown

### `NewsService::fetch_all_news(bool force, ArticlesCallback cb)`
- Checks `CacheManager` under `"news:articles"`. If cache is hit and `!force`, returns cached list immediately.
- Loads effective feeds (merging static list from `default_feeds()` and custom database rows in `RssFeedRepository`).
- Issues concurrent HTTP requests using `nam_->get()`. Tracked via a thread-safe atomic counter `remaining`.
- Triggers sorting (by timestamp descending) and serialization when `remaining == 0`.

### `NewsService::parse_rss_xml(const QByteArray& xml, const RSSFeed& feed)`
- Operates a fast `QXmlStreamReader` to extract standard tag fields (`item`, `entry`, `title`, `description`, `pubDate`, `guid`, `link`).
- Invokes `strip_html()` to remove markup tags using regex, capping summary descriptions to `kSummaryMaxChars` (300 characters).
- Runs `enrich_article()` on the completed article before appending it to the parser's collection.

### `NewsService::enrich_article(NewsArticle& article)`
- **Sentiment Weighting:** Computes the net sentiment by matching lowercase words against static positive lists (e.g., *surge, soaring, breakthrough*) and negative lists (e.g., *crash, plunge, bankruptcy*).
- **Ticker Extraction:** Extracts up to 5 tickers by capturing 2–5 letter uppercase words, filtering out common prepositions and stop words (e.g., *THE, FOR, AND*).
- **Language Detection:** Scans the unicode ranges of characters in the headline to detect Asian scripts (`ja` / `ko` / `zh`), Cyrillic (`ru`), Arabic (`ar`), Devanagari (`hi`), defaulting to English (`en`).
- **Threat Scoring:** Delegates to `classify_threat()` to score potential global regulatory, market, or security threat factors.

### `NewsService::connect_live_feed(const QString& ws_url)`
- Spawns a `QWebSocket` connecting to the `/ws/news` endpoint.
- Upon receiving a text message:
  1. Parses the JSON packet.
  2. Applies `enrich_article()`.
  3. Deserializes the current cache list, prepends the new article, re-caches the list, and emits `articles_partial(updated, 1, 1)`.
  4. Automatically tries reconnecting every 10 seconds if disconnected.
