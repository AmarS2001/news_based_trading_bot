"""
tbot.config – Constants, feed registry, and configuration.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# ── Paths & DB ───────────────────────────────────────────────────────────────
DB_PATH = os.environ.get("TBOT_DB_PATH", "tbot.db")
RISK_FREE_RATE = float(os.environ.get("TBOT_RISK_FREE_RATE", "0.065"))
ACCOUNT_EQUITY = float(os.environ.get("TBOT_ACCOUNT_EQUITY", "1000000"))
LOG_LEVEL = os.environ.get("TBOT_LOG_LEVEL", "INFO")

# ── Upstox NSE Instrument Master ─────────────────────────────────────────────
UPSTOX_NSE_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)

# ── Market Hours (IST) ───────────────────────────────────────────────────────
MARKET_OPEN_IST = "09:15"
MARKET_CLOSE_IST = "15:30"
IST_TZ = "Asia/Kolkata"

# ── Annualisation factors ─────────────────────────────────────────────────────
TRADING_DAYS_PER_YEAR = 252

# ── Liquidity / Market-Depth Defaults ("good buyers & sellers") ───────────────
MIN_MEDIAN_DAILY_TURNOVER_CR = float(os.environ.get("TBOT_MIN_MEDIAN_TURNOVER_CR", "25.0"))
MIN_AVG_DAILY_TURNOVER_CR = float(os.environ.get("TBOT_MIN_AVG_TURNOVER_CR", "30.0"))
MIN_MEDIAN_DAILY_VOLUME = int(os.environ.get("TBOT_MIN_MEDIAN_VOLUME", "50000"))
MIN_LIQUID_PRICE_INR = float(os.environ.get("TBOT_MIN_LIQUID_PRICE", "50.0"))
MAX_CIRCUIT_LOCK_DAYS_20D = int(os.environ.get("TBOT_MAX_CIRCUIT_DAYS", "1"))

# ── HTTP ──────────────────────────────────────────────────────────────────────
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
HTTP_TIMEOUT = 30  # seconds

# ── RSS Feed Registry ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FeedDef:
    """Definition of a single RSS feed source."""
    feed_id: str
    name: str
    tier: int
    feed_type: str  # "dynamic" | "static"
    url_template: str
    poll_interval_min: int = 60  # recommended poll interval in minutes
    tags: list[str] = field(default_factory=list)
    alt_urls: list[str] = field(default_factory=list)


FEED_REGISTRY: list[FeedDef] = [
    # ── Dynamic / Parameterised ──────────────────────────────────────────
    FeedDef(
        feed_id="IN-RSS-05",
        name="Google News India",
        tier=1,
        feed_type="dynamic",
        url_template="https://news.google.com/rss/search?q={QUERY}&hl=en-IN&gl=IN&ceid=IN:en",
        poll_interval_min=15,
        tags=["google", "news", "dynamic"],
    ),
    FeedDef(
        feed_id="IN-RSS-06",
        name="Yahoo Finance India Ticker Headlines",
        tier=1,
        feed_type="dynamic",
        url_template="https://finance.yahoo.com/rss/headline?s={TICKERS}",
        poll_interval_min=15,
        tags=["yahoo", "finance", "dynamic"],
    ),
    FeedDef(
        feed_id="IN-RSS-03",
        name="NSE Corporate Announcements",
        tier=1,
        feed_type="dynamic",
        url_template="https://www.nseindia.com/companies-listing/corporate-filings-actions?symbol={SYMBOL}",
        poll_interval_min=30,
        tags=["nse", "filings", "dynamic"],
    ),
    # ── Tier 1 — Static — Regulators & Exchanges ────────────────────────
    FeedDef(
        feed_id="IN-RSS-01",
        name="SEBI Official RSS",
        tier=1,
        feed_type="static",
        url_template="https://www.sebi.gov.in/sebirss.xml",
        poll_interval_min=60,
        tags=["sebi", "regulator"],
    ),
    FeedDef(
        feed_id="IN-RSS-02",
        name="RBI Press Releases",
        tier=1,
        feed_type="static",
        url_template="https://rbi.org.in/pressreleases_rss.xml",
        poll_interval_min=60,
        tags=["rbi", "regulator", "policy"],
        alt_urls=["https://rbi.org.in/Scripts/rss.aspx"],
    ),
    FeedDef(
        feed_id="IN-RSS-04",
        name="BSE India RSS",
        tier=1,
        feed_type="static",
        url_template="https://beta.bseindia.com/rss-feed.html",
        poll_interval_min=60,
        tags=["bse", "exchange"],
    ),
    # ── Tier 2 — High Market Wires & Financial Portals ───────────────────
    FeedDef(
        feed_id="IN-RSS-07",
        name="Moneycontrol Latest News",
        tier=2,
        feed_type="static",
        url_template="https://www.moneycontrol.com/rss/latestnews.xml",
        poll_interval_min=30,
        tags=["moneycontrol", "news"],
    ),
    FeedDef(
        feed_id="IN-RSS-08",
        name="Economic Times — Stocks & Markets",
        tier=2,
        feed_type="static",
        url_template="https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
        poll_interval_min=30,
        tags=["et", "stocks", "markets"],
    ),
    FeedDef(
        feed_id="IN-RSS-09",
        name="Livemint — Markets",
        tier=2,
        feed_type="static",
        url_template="https://www.livemint.com/rss/markets",
        poll_interval_min=30,
        tags=["livemint", "markets"],
    ),
    FeedDef(
        feed_id="IN-RSS-10",
        name="Livemint — Companies",
        tier=2,
        feed_type="static",
        url_template="https://www.livemint.com/rss/companies",
        poll_interval_min=30,
        tags=["livemint", "companies"],
    ),
    FeedDef(
        feed_id="IN-RSS-11",
        name="Moneycontrol IPO News",
        tier=2,
        feed_type="static",
        url_template="https://www.moneycontrol.com/rss/iponews.xml",
        poll_interval_min=60,
        tags=["moneycontrol", "ipo"],
    ),
    FeedDef(
        feed_id="IN-RSS-12",
        name="Economic Times — Commodities",
        tier=2,
        feed_type="static",
        url_template="https://economictimes.indiatimes.com/markets/commodities/rssfeeds/1808152121.cms",
        poll_interval_min=60,
        tags=["et", "commodities"],
    ),
    FeedDef(
        feed_id="IN-RSS-13",
        name="Livemint — Industry",
        tier=2,
        feed_type="static",
        url_template="https://www.livemint.com/rss/industry",
        poll_interval_min=60,
        tags=["livemint", "industry"],
    ),
    # ── Tier 3 — Moderate Analysis & Sentiment ───────────────────────────
    FeedDef(
        feed_id="IN-RSS-14",
        name="Livemint — Money",
        tier=3,
        feed_type="static",
        url_template="https://www.livemint.com/rss/money",
        poll_interval_min=120,
        tags=["livemint", "money"],
    ),
    FeedDef(
        feed_id="IN-RSS-15",
        name="Groww Blog — Stocks",
        tier=3,
        feed_type="static",
        url_template="https://groww.in/blog/category/stocks",
        poll_interval_min=360,
        tags=["groww", "blog", "stocks"],
    ),
    FeedDef(
        feed_id="IN-RSS-16",
        name="Tickertape Blog",
        tier=3,
        feed_type="static",
        url_template="https://www.tickertape.in/blog",
        poll_interval_min=360,
        tags=["tickertape", "blog"],
    ),
    FeedDef(
        feed_id="IN-RSS-17",
        name="Trade Brains Feed",
        tier=3,
        feed_type="static",
        url_template="https://tradebrains.in/feed",
        poll_interval_min=120,
        tags=["tradebrains", "analysis"],
    ),
    FeedDef(
        feed_id="IN-RSS-18",
        name="Equitymaster",
        tier=3,
        feed_type="static",
        url_template="https://www.equitymaster.com",
        poll_interval_min=360,
        tags=["equitymaster", "analysis"],
    ),
    # ── Tier 4 — Daily / Macro / Policy Digests ─────────────────────────
    FeedDef(
        feed_id="IN-RSS-19",
        name="Livemint — News (General/Policy)",
        tier=4,
        feed_type="static",
        url_template="https://www.livemint.com/rss/news",
        poll_interval_min=120,
        tags=["livemint", "policy", "general"],
    ),
    FeedDef(
        feed_id="IN-RSS-20",
        name="Livemint — Budget",
        tier=4,
        feed_type="static",
        url_template="https://www.livemint.com/rss/budget",
        poll_interval_min=1440,
        tags=["livemint", "budget"],
    ),
    FeedDef(
        feed_id="IN-RSS-21",
        name="Livemint — Opinion",
        tier=4,
        feed_type="static",
        url_template="https://www.livemint.com/rss/opinion",
        poll_interval_min=360,
        tags=["livemint", "opinion"],
    ),
    FeedDef(
        feed_id="IN-RSS-22",
        name="Livemint — Politics",
        tier=4,
        feed_type="static",
        url_template="https://www.livemint.com/rss/politics",
        poll_interval_min=360,
        tags=["livemint", "politics"],
    ),
]

FEED_BY_ID: dict[str, FeedDef] = {f.feed_id: f for f in FEED_REGISTRY}

# ── Nifty 50 & Nifty Next 50 watchlist symbols ──────────────────────────────
NIFTY_50_SYMBOLS: list[str] = [
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BSE", "BAJAJ-AUTO", "BAJFINANCE",
    "BAJAJFINSV", "BEL", "BHARTIARTL", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT", "ETERNAL",
    "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HINDALCO", "HINDUNILVR", "ICICIBANK", "ITC",
    "INFY", "INDIGO", "JSWSTEEL", "JIOFIN", "KOTAKBANK", "LT", "M&M", "MARUTI",
    "MAXHEALTH", "NTPC", "NESTLEIND", "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SHRIRAMFIN",
    "SBIN", "SUNPHARMA", "TCS", "TATACONSUM", "TMPV", "TATASTEEL", "TECHM", "TITAN",
    "TRENT", "ULTRACEMCO",
]

NIFTY_NEXT_50_SYMBOLS: list[str] = [
    "ABB", "ADANIENSOL", "ADANIGREEN", "ADANIPOWER", "AMBUJACEM", "DMART", "BAJAJHLDNG", "BANKBARODA",
    "BPCL", "BOSCHLTD", "BRITANNIA", "CGPOWER", "CANBK", "CHOLAFIN", "CUMMINSIND", "DLF",
    "DIVISLAB", "GAIL", "GODREJCP", "HDFCAMC", "HAL", "HINDZINC", "POWERINDIA", "HYUNDAI",
    "IOC", "IRFC", "JINDALSTEL", "LTM", "MAZDOCK", "MUTHOOTFIN", "PIDILITIND", "POLYCAB",
    "PFC", "PNB", "MOTHERSON", "ENRIN", "SIEMENS", "SOLARINDS", "TVSMOTOR", "TATACAP",
    "TMCV", "TATAPOWER", "TORNTPHARM", "UNIONBANK", "VBL", "VAML", "VEDL", "IDEA",
    "WIPRO", "ZYDUSLIFE",
]

NIFTY_MIDCAP_150_SYMBOLS: list[str] = [
    "360ONE", "AIAENG", "APLAPOLLO", "AUBANK", "ABBOTINDIA", "ATGL", "ABCAPITAL", "AJANTPHARM",
    "ALKEM", "ANTHEM", "APARINDS", "ASHOKLEY", "ASTERDM", "ASTRAL", "AUROPHARMA", "AIIL",
    "BAJAJHFL", "BALKRISIND", "BANKINDIA", "MAHABANK", "BERGEPAINT", "BDL", "BHARATFORG", "BHEL",
    "BHARTIHEXA", "GROWW", "BIOCON", "BLUESTARCO", "CRISIL", "COCHINSHIP", "COFORGE", "COLPAL",
    "CONCOR", "COROMANDEL", "DABUR", "DALBHARAT", "DIXON", "EMBASSY", "ENDURANCE", "ESCORTS",
    "EXIDEIND", "NYKAA", "FEDERALBNK", "FACT", "FORTIS", "GVT&D", "GMRAIRPORT", "GICRE",
    "GLAXO", "GLENMARK", "MEDANTA", "GODFRYPHLP", "GODREJIND", "GODREJPROP", "FLUOROCHEM", "HDBFS",
    "HAVELLS", "HEROMOTOCO", "HEXT", "HINDCOPPER", "HINDPETRO", "HUDCO", "ICICILIFE", "ICICIGI",
    "ICICIAMC", "IDFCFIRSTB", "ITCHOTELS", "INDIANB", "INDHOTEL", "IOB", "IRCTC", "IREDA",
    "INDUSTOWER", "INDUSINDBK", "NAUKRI", "IPCALAB", "JKCEMENT", "JSWENERGY", "JSWINFRA", "JSL",
    "JUBLFOOD", "KPRMILL", "KEI", "KALYANKJIL", "LTF", "LTTS", "LGEINDIA", "LICHSGFIN",
    "LAURUSLABS", "LENSKART", "LICI", "LINDEINDIA", "LLOYDSME", "LODHA", "LUPIN", "MRF",
    "M&MFIN", "MANKIND", "MARICO", "MFSL", "MEESHO", "MOTILALOFS", "MPHASIS", "MCX",
    "NHPC", "NLCINDIA", "NMDC", "NTPCGREEN", "NH", "NATIONALUM", "NAM-INDIA", "OBEROIRLTY",
    "OIL", "PAYTM", "OFSS", "POLICYBZR", "PIIND", "PAGEIND", "PATANJALI", "PERSISTENT",
    "PETRONET", "PHOENIXLTD", "PIRAMALFIN", "PREMIERENE", "PRESTIGE", "RECLTD", "RADICO", "RVNL",
    "SBICARD", "SRF", "SCHAEFFLER", "SHREECEM", "SAIL", "SUNDARMFIN", "SUPREMEIND", "SUZLON",
    "SWIGGY", "TATACOMM", "TATAINVEST", "THERMAX", "TORNTPOWER", "TIINDIA", "UNOMINDA", "UPL",
    "UBL", "UNITDSPR", "VMM", "VOLTAS", "WAAREEENER", "YESBANK",
]

NIFTY_SMALLCAP_250_SYMBOLS: list[str] = [
    "ACC", "ACMESOLAR", "AWL", "AADHARHFC", "AARTIIND", "AAVAS", "ACE", "ACUTAAS",
    "ABREL", "ABSLAMC", "CPPLUS", "AEGISLOG", "AEGISVOPAK", "AETHER", "AFCONS", "AFFLE",
    "ABDL", "ARE&M", "AMBER", "ANANDRATHI", "ANANTRAJ", "ANGELONE", "ANURAS", "APOLLOTYRE",
    "APTUS", "ASAHIINDIA", "ATHERENERG", "ATUL", "AVANTIFEED", "AZAD", "BEML", "BLS",
    "BAGMANE", "BALRAMCHIN", "BANDHANBNK", "BATAINDIA", "BELRISE", "BHARATCOAL", "BSOFT", "BBOX",
    "FIRSTCRY", "BRIGADE", "BIRET", "CCL", "CESC", "CIEINDIA", "CANFINHOME", "CANHLIFE",
    "CAPLIPOINT", "CGCL", "CARBORUNIV", "CARTRADE", "CASTROLIND", "CEATLTD", "CEMPRO", "CENTRALBK",
    "CDSL", "CMPDI", "CHAMBLFERT", "CHENNPETRO", "CHOICEIN", "CHOLAHLDNG", "CUB", "CLEANMAX",
    "CLEAN", "COHANCE", "CAMS", "CONCORDBIO", "CRAFTSMAN", "CREDITACC", "CROMPTON", "CUPID",
    "CYIENT", "DOMS", "DATAPATTNS", "DEEPAKFERT", "DEEPAKNTR", "DELHIVERY", "DEVYANI", "LALPATHLAB",
    "EIDPARRY", "EIHOTEL", "ELECON", "ELGIEQUIP", "EMAMILTD", "EMCURE", "EMMVEE", "ENGINERSIN",
    "FINCABLES", "FSL", "FIVESTAR", "FORCEMOT", "FRACTAL", "GABRIEL", "GALLANTT", "GRSE",
    "GILLETTE", "GLAND", "GPIL", "GRANULES", "GRAPHITE", "GRAVITA", "GESHIP", "GMDCLTD",
    "HBLENGINE", "HEGAM", "HFCL", "HSCL", "HOMEFIRST", "HONASA", "HONAUT", "IDBI",
    "IFCI", "IIFL", "INOXINDIA", "IRB", "IRCON", "ITI", "INDIACEM", "INDIAMART",
    "IEX", "IGL", "INOXWIND", "INTELLECT", "IGIL", "IKS", "JBMA", "JKTYRE",
    "JMFINANCIL", "JSWCEMENT", "JAINREC", "JPPOWER", "J&KBANK", "JINDALSAW", "JUBLINGREA", "JWL",
    "JYOTICNC", "KPITTECH", "KSB", "KAJARIACER", "KPIL", "KARURVYSYA", "KAYNES", "KEC",
    "KFINTECH", "KIRLOSBROS", "KIRLOSENG", "KIMS", "LTFOODS", "LEMONTREE", "MMTC", "MTARTECH",
    "MGL", "MANAPPURAM", "MRPL", "MINDACORP", "MSUMI", "NATCOPHARM", "NBCC", "NCC",
    "NSLNISP", "NAVA", "NAVINFLUOR", "NETWEB", "NEULANDLAB", "NUVAMA", "NUVOCO", "OLAELEC",
    "OLECTRA", "ONESOURCE", "PCBL", "PGEL", "PNBHOUSING", "PTCIL", "PVRINOX", "PARADEEP",
    "PWL", "PINELABS", "PPLPHARMA", "POLYMED", "POONAWALLA", "PFOCUS", "PRIVISCL", "RRKABEL",
    "RBLBANK", "RHIM", "RITES", "RAILTEL", "RAINBOW", "RKFORGE", "REDINGTON", "RPOWER",
    "RUBICON", "SJVN", "SHRIPISTON", "SAGILITY", "SAILIFE", "SAMMAANCAP", "SANSERA", "SARDAEN",
    "SCHNEIDER", "SCI", "SHYAMMETL", "SIGNATURE", "SOBHA", "SONACOMS", "STARHEALTH", "STLTECH",
    "SUMICHEM", "SUNTV", "SWANCORP", "SYNGENE", "SYRMA", "TBOTEK", "TDPOWERSYS", "TATACHEM",
    "TATAELXSI", "TATATECH", "TTML", "TECHNOE", "TEGA", "TEJASNET", "TENNIND", "THANGAMAYL",
    "NIACL", "RAMCOCEM", "TIMKEN", "TITAGARH", "TARIL", "TRIDENT", "TRITURBINE", "UCOBANK",
    "UTIAMC", "URBANCO", "USHAMART", "VTL", "VISL", "VOGL", "VEDPOWER", "VIJAYA",
    "WELCORP", "WELSPUNLIV", "WHIRLPOOL", "WOCKPHARMA", "ZFCVINDIA", "ZEEL", "ZENTEC", "ZENSARTECH",
    "ZYDUSWELL", "ECLERX",
]
