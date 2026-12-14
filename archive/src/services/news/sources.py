from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class MarketNewsSource(BaseModel):
    """Indian market-news outlet used to bias SearXNG queries."""

    model_config = ConfigDict(frozen=True)

    name: str
    domain: str
    keyword: str


# Outlets the bot should prefer when fetching symbol news.
INDIAN_MARKET_NEWS_SOURCES: tuple[MarketNewsSource, ...] = (
    MarketNewsSource(name="Bombay Stock Exchange (BSE)", domain="bseindia.com", keyword="BSE"),
    MarketNewsSource(name="Business Standard", domain="business-standard.com", keyword="Business Standard"),
    MarketNewsSource(name="CNBC TV18", domain="cnbctv18.com", keyword="CNBC TV18"),
    MarketNewsSource(name="Mint (Livemint)", domain="livemint.com", keyword="Livemint"),
    MarketNewsSource(name="Moneycontrol", domain="moneycontrol.com", keyword="Moneycontrol"),
    MarketNewsSource(name="National Stock Exchange (NSE)", domain="nseindia.com", keyword="NSE"),
    MarketNewsSource(name="NDTV Profit", domain="ndtvprofit.com", keyword="NDTV Profit"),
    MarketNewsSource(name="ScoutQuest", domain="scoutquest.in", keyword="ScoutQuest"),
    MarketNewsSource(
        name="The Economic Times (ET Markets)",
        domain="economictimes.com",
        keyword="Economic Times",
    ),
    MarketNewsSource(
        name="The Hindu Business Line",
        domain="thehindubusinessline.com",
        keyword="Hindu Business Line",
    ),
    MarketNewsSource(name="Zerodha Pulse", domain="pulse.zerodha.com", keyword="Zerodha Pulse"),
    MarketNewsSource(name="Google Finance", domain="google.com", keyword="Google Finance"),
)

# SearXNG queries with many OR site: clauses can get truncated; batch domains.
_SITE_QUERY_BATCH_SIZE = 5


class MarketNewsSearchPlan(BaseModel):
    """One SearXNG request in a multi-query market-news fetch."""

    model_config = ConfigDict(frozen=True)

    query: str
    categories: str


def build_market_search_plans(symbol: str) -> list[MarketNewsSearchPlan]:
    """Build parallel queries for symbol market news.

    Combines Indian-outlet targeting with a broad global news search so results
    are not limited to the listed domains:
    1. site: restrictions on known Indian domains (general category)
    2. keyword bias with outlet names (e.g. "TCS NDTV Profit Moneycontrol …")
    3. global market-news search (news category — Bing/Google news, any source)
    """
    normalized = symbol.strip()
    domains = [source.domain for source in INDIAN_MARKET_NEWS_SOURCES]
    site_plans: list[MarketNewsSearchPlan] = []
    for start in range(0, len(domains), _SITE_QUERY_BATCH_SIZE):
        batch = domains[start : start + _SITE_QUERY_BATCH_SIZE]
        site_filter = " OR ".join(f"site:{domain}" for domain in batch)
        site_plans.append(
            MarketNewsSearchPlan(
                query=f"{normalized} ({site_filter})",
                categories="general",
            )
        )

    # Keyword bias like "TCS NDTV Profit Moneycontrol" (user-suggested style).
    keyword_outlets = (
        "NDTV Profit",
        "Moneycontrol",
        "Economic Times",
        "Livemint",
        "CNBC TV18",
        "Business Standard",
    )
    keyword_plan = MarketNewsSearchPlan(
        query=f"{normalized} {' '.join(keyword_outlets)}",
        categories="general",
    )
    global_plan = MarketNewsSearchPlan(
        query=f"{normalized} market news",
        categories="news",
    )
    return [*site_plans, keyword_plan, global_plan]
