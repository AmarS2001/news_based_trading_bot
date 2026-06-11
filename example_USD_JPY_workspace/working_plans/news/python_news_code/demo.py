import json
from news_classifier import NewsClassifier
from news_nlp_processor import NewsNlpProcessor

# Simulated input feed articles mapping different sectors, sources, and priorities
RAW_ARTICLES = [
    {
        "headline": "FLASH: Fed Chair Powell announces rate hike by 50bps to suppress inflation",
        "summary": "The Federal Reserve raised interest rates in a bid to curb rising CPI prices. Powell stated that robust employment figures justify further economic tightening.",
        "source": "Bloomberg",
        "region": "US"
    },
    {
        "headline": "ALERT: SEC launches antitrust probe into Microsoft AI investments",
        "summary": "The Securities and Exchange Commission opened an inquiry into whether Microsoft's partnership with OpenAI violates antitrust laws. Google and Apple shares fell.",
        "source": "Reuters",
        "region": "GLOBAL"
    },
    {
        "headline": "ZeroHedge: Sovereign default fears grow as bank run begins in eastern region",
        "summary": "A sudden rush of depositors has triggered halts at local branches. Multiple analysts warn of a potential sovereign default risk.",
        "source": "ZeroHedge",
        "region": "GLOBAL"
    },
    {
        "headline": "TASS: President Putin deploys military troops to border for exercises",
        "summary": "Russian military exercises have commenced near the northern border, drawing warnings from NATO officials and President Biden.",
        "source": "TASS",
        "region": "RU"
    },
    {
        "headline": "NVIDIA stock surges to record high following breakthrough AI chips launch",
        "summary": "Nvidia unveiled its new generation of accelerators, sparking a major stock rally across the semiconductor sector. Analysts upgraded MSFT and NVDA outlooks.",
        "source": "CNBC",
        "region": "US"
    },
    {
        "headline": "Fed raises interest rates by 50 basis points to fight soaring inflation",
        "summary": "Jerome Powell delivered a major announcement confirming interest rate hikes. Financial markets tumbled in response to the news.",
        "source": "Daily Mail",
        "region": "US"
    },
    {
        "headline": "Russian forces launch missile strikes near Kyiv during military exercise",
        "summary": "Explosions were heard in Ukraine capital Kyiv as Russian troops conducted long-range drills. The NATO alliance has condemned the aggression.",
        "source": "RT",
        "region": "UA"
    }
]

def main():
    print("=============================================================")
    # 1. Initialize Processor Modules
    classifier = NewsClassifier()
    nlp = NewsNlpProcessor()

    # 2. Run Ingestion Enrichment & Classification
    print("1. RUNNING NEWS CLASSIFICATION & ENRICHMENT PIPELINE (PHASE 1)...")
    enriched_articles = []
    for art in RAW_ARTICLES:
        res = classifier.enrich_article(art)
        enriched_articles.append(res)
        
        print(f"\nHeadline:  {res['headline']}")
        print(f"|-- Category:   {res['category']} ({res['lang'].upper()})")
        print(f"|-- Priority:   {res['priority']} | Impact: {res['impact']} | Sentiment: {res['sentiment']}")
        print(f"|-- Threat:     Level: {res['threat']['level']} | Category: {res['threat']['category']} (Conf: {res['threat']['confidence'] * 100}%)")
        print(f"|-- Publisher:  {res['source']} (Flag: {res['source_flag']})")
    
    print("\n=============================================================")
    
    # 3. Run Named Entity Recognition & Global Metrics
    print("2. RUNNING NAMED ENTITY EXTRACTION (PHASE 2 - NER)...")
    ner_result = nlp.extract_entities(enriched_articles)
    
    print("\nTop Countries Extracted:")
    for c in ner_result["top_countries"]:
        print(f"  - {c['code']}: {c['count']} occurrences")
        
    print("\nTop Organizations Extracted:")
    for o in ner_result["top_organizations"]:
        print(f"  - {o['name']}: {o['count']} occurrences")
        
    print("\nTop People Extracted:")
    for p in ner_result["top_people"]:
        print(f"  - {p['name']}: {p['count']} occurrences")
        
    print("\nTop Tickers Extracted:")
    for t in ner_result["top_tickers"]:
        print(f"  - {t['symbol']}: {t['count']} occurrences")
 
    print("\nIndividual Article Entity Extractions:")
    for i, item in enumerate(ner_result["entities_per_article"]):
        print(f"  Article #{i+1}: {item['headline']}")
        if item['countries']:
            print(f"    |-- Countries:     {', '.join([c['name'] for c in item['countries']])}")
        if item['organizations']:
            print(f"    |-- Organizations: {', '.join(item['organizations'])}")
        if item['people']:
            print(f"    |-- People:        {', '.join(item['people'])}")
        if item['tickers']:
            print(f"    +-- Tickers:       {', '.join(item['tickers'])}")

    print("\n=============================================================")

    # 4. Run Semantic TF-IDF Clustering
    print("3. RUNNING SEMANTIC CLUSTERING (PHASE 2 - CLUSTER)...")
    clusters = nlp.cluster_semantic(enriched_articles, threshold=0.25)
    
    print(f"\nFound {len(clusters)} Semantic Cluster Groups:")
    for idx, c in enumerate(clusters):
        print(f"\nCluster Group #{idx+1} (Size: {c['size']}):")
        print(f"  Lead Headline: {c['lead_headline']} [{c['lead_source']}]")
        print("  Matching articles:")
        for match in c["matching_articles"]:
            print(f"    - {match['headline']} [{match['source']}]")

    print("\n=============================================================")

if __name__ == "__main__":
    main()
