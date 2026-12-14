import re
import math
from collections import Counter
from typing import List, Dict, Any

# Country Database
COUNTRIES = {
    "united states": "US", "usa": "US", "u.s.": "US", "america": "US",
    "china": "CN", "chinese": "CN", "beijing": "CN", "shanghai": "CN",
    "russia": "RU", "russian": "RU", "moscow": "RU", "kremlin": "RU",
    "ukraine": "UA", "ukrainian": "UA", "kyiv": "UA", "kiev": "UA",
    "united kingdom": "GB", "britain": "GB", "british": "GB", "london": "GB", "uk": "GB",
    "germany": "DE", "german": "DE", "berlin": "DE",
    "france": "FR", "french": "FR", "paris": "FR",
    "japan": "JP", "japanese": "JP", "tokyo": "JP",
    "india": "IN", "indian": "IN", "mumbai": "IN", "delhi": "IN",
    "canada": "CA", "canadian": "CA",
    "australia": "AU", "australian": "AU",
    "south korea": "KR", "korean": "KR", "seoul": "KR",
    "north korea": "KP", "pyongyang": "KP",
    "iran": "IR", "iranian": "IR", "tehran": "IR",
    "israel": "IL", "israeli": "IL", "tel aviv": "IL",
    "palestine": "PS", "palestinian": "PS", "gaza": "PS",
    "saudi arabia": "SA", "saudi": "SA", "riyadh": "SA",
    "european union": "EU", "eu": "EU", "brussels": "EU",
}

# Organizations
ORGANIZATIONS = {
    "nato": "NATO", "united nations": "UN", "un": "UN",
    "imf": "IMF", "world bank": "World Bank",
    "federal reserve": "Federal Reserve", "the fed": "Federal Reserve",
    "ecb": "ECB", "european central bank": "ECB",
    "sec": "SEC", "securities and exchange": "SEC",
    "opec": "OPEC", "opec+": "OPEC+",
    "apple": "Apple", "google": "Google", "alphabet": "Alphabet",
    "microsoft": "Microsoft", "amazon": "Amazon", "meta": "Meta",
    "nvidia": "NVIDIA", "tesla": "Tesla", "openai": "OpenAI",
}

# Titles regex patterns for Person extraction
PERSON_TITLES = [
    r"\b(president|prime minister|chancellor|king|queen|prince|ceo|cfo|chairman|director|secretary|governor|general)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)",
    r"\b(mr|mrs|ms|dr|prof)\.\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)",
]

# Known people map
KNOWN_PERSONS = {
    "biden": "Joe Biden", "trump": "Donald Trump", "obama": "Barack Obama",
    "putin": "Vladimir Putin", "xi jinping": "Xi Jinping", "xi": "Xi Jinping",
    "modi": "Narendra Modi", "macron": "Emmanuel Macron",
    "scholz": "Olaf Scholz", "starmer": "Keir Starmer",
    "zelensky": "Volodymyr Zelensky", "netanyahu": "Benjamin Netanyahu",
    "musk": "Elon Musk", "bezos": "Jeff Bezos", "zuckerberg": "Mark Zuckerberg",
    "powell": "Jerome Powell", "lagarde": "Christine Lagarde", "yellen": "Janet Yellen",
}

# Tickers stop words
COMMON_STOP_WORDS = {
    "THE", "FOR", "AND", "BUT", "NOT", "FROM", "WITH", "THIS", "THAT", "HAVE", "WILL", "BEEN", 
    "THEY", "WERE", "SAID", "HAS", "ITS", "NEW", "ARE", "WAS", "WHO", "HOW", "WHY", "ALL", 
    "CAN", "MAY", "NOW", "SEC", "GDP", "CEO", "CFO", "IPO", "ETF", "CPI", "PMI"
}

# Semantic synonym mapping for text normalization in TF-IDF
SYNONYMS = {
    "fed": "federal_reserve", "federal": "federal_reserve", "reserve": "federal_reserve",
    "ecb": "european_central_bank",
    "boj": "bank_of_japan",
    "boe": "bank_of_england",
    "pboc": "peoples_bank_china",
    "nato": "nato_alliance",
    "sanctioned": "sanction", "sanctions": "sanction",
    "rates": "interest_rate", "rate": "interest_rate",
    "inflation": "inflation_cpi",
    "troops": "military_troops", "soldiers": "military_troops",
    "missiles": "missile", "strikes": "strike", "attacked": "attack", "attacks": "attack",
    "crashed": "crash", "crashes": "crash",
    "rallied": "rally", "rallies": "rally",
}

class NewsNlpProcessor:
    """Implements advanced Python NER, known-entity scanning and manual TF-IDF semantic clustering."""

    def extract_entities(self, articles: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract countries, organizations, people, and tickers from a batch of articles."""
        all_countries = Counter()
        all_orgs = Counter()
        all_people = Counter()
        all_tickers = Counter()
        per_article = []

        for article in articles:
            headline = article.get("headline", "")
            summary = article.get("summary", "")
            combined_text = f"{headline} {summary}"
            text_lower = combined_text.lower()

            countries = []
            orgs = []
            people = []
            tickers = []

            # 1. Countries
            for pattern, code in COUNTRIES.items():
                if len(pattern) <= 4 or " " not in pattern:
                    if re.search(r'\b' + re.escape(pattern) + r'\b', text_lower):
                        countries.append({"name": pattern.title(), "code": code})
                        all_countries[code] += 1
                else:
                    if pattern in text_lower:
                        countries.append({"name": pattern.title(), "code": code})
                        all_countries[code] += 1

            # 2. Organizations
            for pattern, name in ORGANIZATIONS.items():
                if re.search(r'\b' + re.escape(pattern) + r'\b', text_lower):
                    orgs.append(name)
                    all_orgs[name] += 1

            # 3. Known People
            for pattern, name in KNOWN_PERSONS.items():
                if re.search(r'\b' + re.escape(pattern) + r'\b', text_lower):
                    people.append(name)
                    all_people[name] += 1

            # 4. Regex Titles for People
            for pat in PERSON_TITLES:
                for match in re.finditer(pat, combined_text):
                    name = match.group(2).strip()
                    # Filter out short or duplicate extractions
                    if len(name) > 3 and name not in people and not name.isupper():
                        people.append(name)
                        all_people[name] += 1

            # 5. Ticker capture (uppercase 2-5 letter words, excluding stops)
            for m in re.finditer(r'\b[A-Z]{2,5}\b', combined_text):
                t = m.group()
                if t not in COMMON_STOP_WORDS:
                    tickers.append(t)
                    all_tickers[t] += 1

            # De-duplicate article elements
            unique_countries = list({c["code"]: c for c in countries}.values())[:5]
            unique_orgs = list(dict.fromkeys(orgs))[:5]
            unique_people = list(dict.fromkeys(people))[:5]
            unique_tickers = list(dict.fromkeys(tickers))[:5]

            per_article.append({
                "headline": headline,
                "countries": unique_countries,
                "organizations": unique_orgs,
                "people": unique_people,
                "tickers": unique_tickers
            })

        return {
            "entities_per_article": per_article,
            "top_countries": [{"code": c, "count": n} for c, n in all_countries.most_common(5)],
            "top_organizations": [{"name": o, "count": n} for o, n in all_orgs.most_common(5)],
            "top_people": [{"name": p, "count": n} for p, n in all_people.most_common(5)],
            "top_tickers": [{"symbol": t, "count": n} for t, n in all_tickers.most_common(5)],
        }

    def cluster_semantic(self, articles: List[Dict[str, Any]], threshold: float = 0.25) -> List[Dict[str, Any]]:
        """Cluster news articles using pure TF-IDF vectorization and Cosine Similarity."""
        if len(articles) < 2:
            return []

        # Tokenizer helper
        def tokenize(text: str) -> List[str]:
            words = re.findall(r'[a-z]{3,}', text.lower())
            stop_words = {
                "the", "and", "for", "are", "but", "not", "you", "all", "can", "had", "was",
                "one", "our", "out", "has", "its", "his", "how", "who", "new", "now", "been",
                "have", "from", "with", "they", "will", "each", "make", "like", "than", "them",
                "then", "what", "when", "that", "this", "said", "over", "into", "also", "some",
                "after", "about", "which", "their", "there"
            }
            return [SYNONYMS.get(w, w) for w in words if w not in stop_words]

        # Process tokens
        docs = [tokenize(a.get("headline", "") + " " + a.get("summary", "")) for a in articles]
        
        # Build Vocabulary and document frequencies
        vocab = {}
        df = Counter()
        for doc in docs:
            seen_words = set(doc)
            for w in doc:
                if w not in vocab:
                    vocab[w] = len(vocab)
                if w not in seen_words:
                    df[w] += 1
                    seen_words.add(w)

        n_docs = len(docs)
        if not vocab:
            return []

        # Vectorizer: term frequency normalized * inverse document frequency
        def tfidf_vector(tokens: List[str]) -> Dict[int, float]:
            tf = Counter(tokens)
            vector = {}
            for w, count in tf.items():
                if w in vocab:
                    idf = math.log((n_docs + 1) / (df[w] + 1)) + 1
                    vector[vocab[w]] = (count / max(len(tokens), 1)) * idf
            return vector

        vectors = [tfidf_vector(doc) for doc in docs]

        # Cosine similarity calculation
        def cosine_similarity(v1: Dict[int, float], v2: Dict[int, float]) -> float:
            shared_dims = set(v1.keys()) & set(v2.keys())
            if not shared_dims:
                return 0.0
            dot_product = sum(v1[k] * v2[k] for k in shared_dims)
            norm_v1 = math.sqrt(sum(val * val for val in v1.values()))
            norm_v2 = math.sqrt(sum(val * val for val in v2.values()))
            if norm_v1 == 0.0 or norm_v2 == 0.0:
                return 0.0
            return dot_product / (norm_v1 * norm_v2)

        # Cluster assignment (single pass matching)
        clusters = []
        assigned = set()

        for i in range(len(vectors)):
            if i in assigned:
                continue
            cluster_indices = [i]
            assigned.add(i)
            for j in range(i + 1, len(vectors)):
                if j in assigned:
                    continue
                if cosine_similarity(vectors[i], vectors[j]) >= threshold:
                    cluster_indices.append(j)
                    assigned.add(j)
            
            # Keep clusters that represent duplicates/groupings (> 1 article)
            if len(cluster_indices) > 1:
                clusters.append(cluster_indices)

        # Build output structure
        formatted_clusters = []
        for indices in clusters:
            items = [{"headline": articles[idx].get("headline", ""), "source": articles[idx].get("source", "")} for idx in indices]
            formatted_clusters.append({
                "lead_headline": items[0]["headline"],
                "lead_source": items[0]["source"],
                "matching_articles": items[1:],
                "size": len(items)
            })

        formatted_clusters.sort(key=lambda c: c["size"], reverse=True)
        return formatted_clusters
