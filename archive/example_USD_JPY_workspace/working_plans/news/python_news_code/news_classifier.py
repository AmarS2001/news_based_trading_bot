import re
import math
from typing import Dict, Any, Tuple

# Configuration constants mapping C++ definitions
POSITIVES = {
    "surge": 3, "soar": 3, "skyrocket": 3, "breakthrough": 3, "boom": 3, "record high": 3,
    "rally": 2, "gain": 2, "rise": 2, "jump": 2, "climb": 2, "spike": 2, "rebound": 2,
    "boost": 2, "beat": 2, "exceed": 2, "upgrade": 2, "profit": 2, "growth": 2,
    "expand": 2, "recover": 2, "victory": 2, "ceasefire": 2, "treaty": 2, "reform": 2,
    "optimism": 2, "milestone": 2, "strong": 1, "robust": 1, "stellar": 1, "buy": 1,
    "positive": 1, "success": 1, "win": 1, "approval": 1, "deal": 1, "confidence": 1,
    "dividend": 1, "progress": 1, "improve": 1, "hope": 1, "support": 1, "bolster": 1,
    "outperform": 1, "bullish": 1, "upside": 1, "favorable": 1, "momentum": 1, "launch": 1,
    "unveil": 1
}

NEGATIVES = {
    "crash": 3, "plunge": 3, "collapse": 3, "devastat": 3, "catastroph": 3, "invasion": 3,
    "war crime": 3, "nuclear": 3, "bankruptcy": 3, "meltdown": 3, "fall": 2, "drop": 2,
    "decline": 2, "tumble": 2, "slide": 2, "slump": 2, "miss": 2, "disappoint": 2,
    "fail": 2, "recession": 2, "crisis": 2, "conflict": 2, "attack": 2, "kill": 2,
    "sanction": 2, "tariff": 2, "escalat": 2, "layoff": 2, "downgrade": 2, "default": 2,
    "fraud": 2, "scandal": 2, "coup": 2, "protest": 2, "disaster": 2, "worst": 1,
    "weak": 1, "loss": 1, "deficit": 1, "fear": 1, "risk": 1, "threat": 1, "warning": 1,
    "sell": 1, "debt": 1, "inflation": 1, "slowdown": 1, "bearish": 1, "negative": 1,
    "volatile": 1, "uncertain": 1, "reject": 1, "ban": 1, "suspend": 1, "investigat": 1,
    "probe": 1, "hack": 1, "leak": 1, "shortage": 1, "disrupt": 1, "shrink": 1
}

CRITICAL_PATTERNS = [
    ("nuclear strike", "conflict", "CRITICAL", 0.95),
    ("nuclear attack", "conflict", "CRITICAL", 0.95),
    ("war declared", "conflict", "CRITICAL", 0.95),
    ("market crash", "market", "CRITICAL", 0.90),
    ("flash crash", "market", "CRITICAL", 0.90),
    ("circuit breaker", "market", "CRITICAL", 0.85),
    ("trading halt", "market", "CRITICAL", 0.85),
    ("bank run", "market", "CRITICAL", 0.90),
    ("sovereign default", "market", "CRITICAL", 0.90),
    ("cyberattack", "cyber", "HIGH", 0.80),
    ("data breach", "cyber", "HIGH", 0.75),
    ("ransomware", "cyber", "HIGH", 0.80),
]

HIGH_PATTERNS = [
    ("invasion", "conflict", "HIGH", 0.85),
    ("airstrike", "conflict", "HIGH", 0.85),
    ("missile launch", "conflict", "HIGH", 0.85),
    ("military deploy", "conflict", "HIGH", 0.80),
    ("coup attempt", "conflict", "HIGH", 0.85),
    ("martial law", "conflict", "HIGH", 0.85),
    ("bankruptcy fil", "market", "HIGH", 0.80),
    ("rate hike", "market", "HIGH", 0.70),
    ("rate cut", "market", "HIGH", 0.70),
    ("earnings miss", "market", "HIGH", 0.75),
    ("profit warning", "market", "HIGH", 0.75),
    ("downgrad", "market", "HIGH", 0.70),
    ("sanction", "regulatory", "HIGH", 0.70),
    ("embargo", "regulatory", "HIGH", 0.75),
    ("earthquake", "natural", "HIGH", 0.80),
    ("tsunami", "natural", "HIGH", 0.85),
    ("hurricane", "natural", "HIGH", 0.75),
    ("pandemic", "natural", "HIGH", 0.80),
]

MEDIUM_PATTERNS = [
    ("protest", "conflict", "MEDIUM", 0.60),
    ("riot", "conflict", "MEDIUM", 0.70),
    ("tension", "conflict", "MEDIUM", 0.50),
    ("escalat", "conflict", "MEDIUM", 0.65),
    ("tariff", "regulatory", "MEDIUM", 0.65),
    ("regulation", "regulatory", "MEDIUM", 0.50),
    ("antitrust", "regulatory", "MEDIUM", 0.60),
    ("investigate", "regulatory", "MEDIUM", 0.55),
    ("layoff", "market", "MEDIUM", 0.60),
    ("recession", "market", "MEDIUM", 0.65),
    ("inflation", "market", "MEDIUM", 0.55),
    ("selloff", "market", "MEDIUM", 0.60),
    ("sell-off", "market", "MEDIUM", 0.60),
    ("volatil", "market", "MEDIUM", 0.50),
    ("wildfire", "natural", "MEDIUM", 0.60),
    ("flood", "natural", "MEDIUM", 0.60),
]

SOURCE_CREDIBILITY = {
    # State Media
    "XINHUA": "STATE MEDIA",
    "CGTN": "STATE MEDIA",
    "GLOBAL TIMES": "STATE MEDIA",
    "RT": "STATE MEDIA",
    "TASS": "STATE MEDIA",
    "SPUTNIK": "STATE MEDIA",
    "PRESS TV": "STATE MEDIA",
    "KCNA": "STATE MEDIA",
    "TRT WORLD": "STATE MEDIA",
    "AL ARABIYA": "STATE MEDIA",
    # Caution
    "ZEROHEDGE": "CAUTION",
    "INFOWARS": "CAUTION",
    "DAILY MAIL": "CAUTION",
    "NY POST": "CAUTION",
}

class NewsClassifier:
    """Implements the rules-based metadata classification logic of Fincept C++ NewsService."""

    @staticmethod
    def strip_html(html: str) -> str:
        return re.sub(r"<[^>]*>", "", html).strip()

    @staticmethod
    def detect_lang_script(headline: str) -> str:
        cjk, cyrillic, arabic, devanagari = 0, 0, 0, 0
        for char in headline:
            u = ord(char)
            if 0x4e00 <= u <= 0x9fff:
                cjk += 1
            elif 0x3040 <= u <= 0x30ff:
                return "ja"
            elif 0xac00 <= u <= 0xd7af:
                return "ko"
            elif 0x0400 <= u <= 0x04ff:
                cyrillic += 1
            elif 0x0600 <= u <= 0x06ff:
                arabic += 1
            elif 0x0900 <= u <= 0x097f:
                devanagari += 1
        
        total = len(headline)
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

    def classify_threat(self, text_lower: str, sentiment: str) -> Dict[str, Any]:
        """Classify level, category and confidence of threat based on pattern priority."""
        # Check Critical Patterns
        for pat, cat, lvl, conf in CRITICAL_PATTERNS:
            if pat in text_lower:
                return {"level": lvl, "category": cat, "confidence": conf}
                
        # Check High Patterns
        for pat, cat, lvl, conf in HIGH_PATTERNS:
            if pat in text_lower:
                return {"level": lvl, "category": cat, "confidence": conf}

        # Check Medium Patterns
        for pat, cat, lvl, conf in MEDIUM_PATTERNS:
            if pat in text_lower:
                return {"level": lvl, "category": cat, "confidence": conf}

        # Check Low Threat: Bearish sentiment articles
        if sentiment == "BEARISH":
            return {"level": "LOW", "category": "general", "confidence": 0.40}

        # Info: Fallback
        return {"level": "INFO", "category": "general", "confidence": 0.30}

    def enrich_article(self, article: Dict[str, Any]) -> Dict[str, Any]:
        """Perform full C++ style metadata and semantic parsing on an article dictionary."""
        headline = article.get("headline", "")
        summary = self.strip_html(article.get("summary", ""))
        source = article.get("source", "").strip().upper()
        
        combined_text = f"{headline} {summary}"
        text_lower = combined_text.lower()

        enriched = {
            "headline": headline,
            "summary": summary,
            "source": article.get("source", ""),
            "region": article.get("region", "GLOBAL"),
            "priority": "ROUTINE",
            "sentiment": "NEUTRAL",
            "impact": "LOW",
            "category": article.get("category", "MARKETS"),
            "lang": "en",
            "threat": {},
            "source_flag": None
        }

        # 1. Priority classification
        if "breaking" in text_lower or "alert" in text_lower:
            enriched["priority"] = "FLASH"
        elif "urgent" in text_lower or "emergency" in text_lower:
            enriched["priority"] = "URGENT"
        elif "announce" in text_lower or "report" in text_lower:
            enriched["priority"] = "BREAKING"

        # 2. Sentiment scoring
        pos_score = sum(wt for w, wt in POSITIVES.items() if w in text_lower)
        neg_score = sum(wt for w, wt in NEGATIVES.items() if w in text_lower)
        net_score = pos_score - neg_score

        if net_score >= 1:
            enriched["sentiment"] = "BULLISH"
        elif net_score <= -1:
            enriched["sentiment"] = "BEARISH"

        # 3. Impact Matrix
        strength = abs(net_score)
        if enriched["priority"] in ("FLASH", "URGENT") or strength >= 6:
            enriched["impact"] = "HIGH"
        elif enriched["priority"] == "BREAKING" or strength >= 3:
            enriched["impact"] = "MEDIUM"

        # 4. Category refinement
        if any(w in text_lower for w in ["earnings", "quarterly results", "eps", "guidance"]):
            enriched["category"] = "EARNINGS"
        elif any(w in text_lower for w in ["crypto", "bitcoin", "ethereum", "blockchain"]):
            enriched["category"] = "CRYPTO"
        elif any(w in text_lower for w in ["missile", "troops", "pentagon", "military"]):
            enriched["category"] = "DEFENSE"
        elif any(w in text_lower for w in ["fed ", "federal reserve", "inflation", "gdp", "interest rate", "central bank"]):
            enriched["category"] = "ECONOMIC"
        elif any(w in text_lower for w in ["s&p 500", "nasdaq", "dow jones", "stock market"]):
            enriched["category"] = "MARKETS"
        elif any(w in text_lower for w in ["energy", "crude", "opec", "natural gas", "oil price"]):
            enriched["category"] = "ENERGY"
        elif any(w in text_lower for w in ["tech", " ai ", "artificial intelligence", "semiconductor"]):
            enriched["category"] = "TECH"
        elif any(w in text_lower for w in ["nato", "ukraine", "russia", "china", "gaza", "geopolit"]):
            enriched["category"] = "GEOPOLITICS"

        # 5. Language Detection
        enriched["lang"] = self.detect_lang_script(headline)

        # 6. Threat Classification
        enriched["threat"] = self.classify_threat(text_lower, enriched["sentiment"])

        # 7. Source Credibility Check
        enriched["source_flag"] = SOURCE_CREDIBILITY.get(source)

        return enriched
