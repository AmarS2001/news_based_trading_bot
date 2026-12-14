# Fincept Terminal: News Analysis, Classification, & Sentiment Pipeline

This document details the news analysis and classification systems used in Fincept Terminal. It covers both the immediate, light-weight rules-based parsing applied on ingest, and the debounced heavyweight NLP/AI pipelines running in the background.

---

## 1. News Analysis Architecture Flow

The analysis pipeline operates in three distinct phases depending on performance and resource costs:
1. **Immediate Ingest Analysis (C++ In-Memory):** Runs on 100% of incoming articles (RSS/Atom or WebSockets). Fast rules-based sentiment weighting, ticker extraction, language script detection, and basic threat classification.
2. **Background NLP/Geo Processing (Python Subprocesses):** Debounced by `enrichment_timer_` (350ms) to prevent flooding. Runs on the top 200 visible articles to extract Named Entities (NER), map locations (lat/lon), and calculate asset correlation signals.
3. **On-Demand AI Analysis (API Calls):** Triggered when the user clicks "Analyze" on a specific article in the `NewsDetailPanel`. Hits the remote `/news/analyze` HTTP endpoint, parses deep insights, and saves them to SQLite.

```mermaid
graph TD
    %% Input Ingestion
    A[Raw Inbound News Article] --> B[Phase 1: In-Memory Ingest Enrichment]
    
    %% Phase 1
    subgraph Phase 1: Rules-Based Classification
        B --> B1[Sentiment Weighting: Pos vs Neg Keywords]
        B --> B2[Priority: Keyword Trigger Checks]
        B --> B3[Category Matcher: Keyword Mapping]
        B --> B4[Ticker Extraction: UPPERCASE regex]
        B --> B5[Script Language Detection]
        B --> B6[Threat Pattern Scans: Category + Level + Conf]
        B --> B7[Source Credibility Flags]
    end

    %% Routing
    B7 --> C[Save to Cache / DataHub]
    C --> D[Render in NewsScreen UI]
    
    %% Phase 2
    D -->|350ms Debounced Timer| E[Phase 2: Python Background Runners]
    subgraph Phase 2: Python NLP & Geolocation
        E -->|news_nlp.py| E1[NER: Person, Org, Country extraction]
        E -->|news_geolocation.py| E2[Geocode Places & Locate Infrastructure]
        E -->|NewsCorrelationService| E3[Asset Correlation Signals & Market Odds]
    end
    
    E1 --> F[Update Intel Side Drawer]
    E2 --> F
    E3 --> F

    %% Phase 3
    D -->|User Clicks 'Analyze'| G[Phase 3: Deep AI Analysis]
    subgraph Phase 3: AI Inference & Persistence
        G -->|HTTP POST /news/analyze| G1[Extract Key Insights & Actor Impact]
        G1 -->|SQLite save_analysis| G2[Cache inside NewsArticleRepository]
    end
    G2 --> H[Render in Detail Panel]
```

---

## 2. Sentiment Weighting & Keyword Classifications

Sentiment is determined by scanning the combined headline and summary (lowercased) for positive and negative financial terms. Each keyword has an assigned weight.

### Sentiment Formula
$$\text{Net Sentiment Score} = \sum (\text{Positive Word Weights}) - \sum (\text{Negative Word Weights})$$

- **BULLISH:** Net Score $\ge 1$
- **BEARISH:** Net Score $\le -1$
- **NEUTRAL:** Net Score $= 0$

### Positive Keyword Weights
* **Weight 3 (Extremely Positive):** *surge, soar, skyrocket, breakthrough, boom, record high*
* **Weight 2 (Highly Positive):** *rally, gain, rise, jump, climb, spike, rebound, boost, beat, exceed, upgrade, profit, growth, expand, recover, victory, ceasefire, treaty, reform, optimism, milestone*
* **Weight 1 (Moderately Positive):** *strong, robust, stellar, buy, positive, success, win, approval, deal, confidence, dividend, progress, improve, hope, support, bolster, outperform, bullish, upside, favorable, momentum, launch, unveil*

### Negative Keyword Weights
* **Weight 3 (Extremely Negative):** *crash, plunge, collapse, devastat, catastroph, invasion, war crime, nuclear, bankruptcy, meltdown*
* **Weight 2 (Highly Negative):** *fall, drop, decline, tumble, slide, slump, miss, disappoint, fail, recession, crisis, conflict, attack, kill, sanction, tariff, escalat, layoff, downgrade, default, fraud, scandal, coup, protest, disaster*
* **Weight 1 (Moderately Negative):** *worst, weak, loss, deficit, fear, risk, threat, warning, sell, debt, inflation, slowdown, bearish, negative, volatile, uncertain, reject, ban, suspend, investigat, probe, hack, leak, shortage, disrupt, shrink*

---

## 3. Threat Classification Matrix

Threat classification matches specific prioritized string patterns. Scans are checked in priority order (**Critical $\rightarrow$ High $\rightarrow$ Medium**). The first match determines the classification.

| Priority | Pattern matched | Threat Category | Threat Level | Default Confidence |
| :--- | :--- | :--- | :--- | :--- |
| **1. Critical** | *nuclear strike, nuclear attack, war declared* | conflict | **CRITICAL** | 95% |
| | *market crash, flash crash, bank run, sovereign default* | market | **CRITICAL** | 90% |
| | *circuit breaker, trading halt* | market | **CRITICAL** | 85% |
| | *cyberattack, ransomware* | cyber | **HIGH** | 80% |
| | *data breach* | cyber | **HIGH** | 75% |
| **2. High** | *invasion, airstrike, missile launch, coup attempt, martial law* | conflict | **HIGH** | 85% |
| | *military deploy* | conflict | **HIGH** | 80% |
| | *bankruptcy fil* | market | **HIGH** | 80% |
| | *rate hike, rate cut, downgrad* | market | **HIGH** | 70% |
| | *earnings miss, profit warning* | market | **HIGH** | 75% |
| | *sanction* | regulatory | **HIGH** | 70% |
| | *embargo* | regulatory | **HIGH** | 75% |
| | *tsunami, earthquake, pandemic* | natural | **HIGH** | 80%–85% |
| **3. Medium**| *protest, escalat, riot* | conflict | **MEDIUM** | 60%–70% |
| | *tariff, antitrust* | regulatory | **MEDIUM** | 60%–65% |
| | *regulation, investigat* | regulatory | **MEDIUM** | 50%–55% |
| | *recession, selloff, layoff* | market | **MEDIUM** | 60%–65% |
| | *flood, wildfire* | natural | **MEDIUM** | 60% |
| **4. Low** | *Any Bearish article with no above matches* | general | **LOW** | 40% |
| **5. Info** | *Default fallback for all other articles* | general | **INFO** | 30% |

---

## 4. Source Credibility Classifications

The system checks publisher source names against credibility categories to warn traders of propaganda or high-volatility commentary.

* **`STATE_MEDIA` Flag:** Applied to government-controlled outlets.
  - Xinhua (China)
  - CGTN (China)
  - Global Times (China)
  - RT (Russia)
  - TASS (Russia)
  - Sputnik (Russia)
  - Press TV (Iran)
  - KCNA (North Korea)
  - TRT World (Turkey)
  - Al Arabiya (Saudi Arabia)
* **`CAUTION` Flag:** Applied to outlets with low editorial verification or sensationalist standards.
  - ZeroHedge
  - InfoWars
  - Daily Mail
  - NY Post

---

## 5. Background Python NLP Pipelines

When articles display on screen, they are batched and sent to background Python runners to compute advanced entity charts and spatial geolocations:

1. **`news_nlp.py` (`extract_entities`):**
   - Extracts Named Entities (Organizations, People, Countries) from text.
   - Dynamically counts frequencies to feed the "Top Trending Entities" side panel widget.
2. **`news_geolocation.py` (`extract_and_geocode`):**
   - Matches mentioned city/regional locations in news summaries.
   - Resolves geographic coordinates (Latitude, Longitude) using geographic database APIs.
   - Triggers `nearby_infrastructure` searches to identify affected facilities (such as oil refineries, transport hubs, pipelines, or tech parks) within a 50km radius.
