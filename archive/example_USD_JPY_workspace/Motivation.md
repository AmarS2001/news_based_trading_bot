# USD/JPY Trading System: Motivation & Architecture Roadmap

This document outlines the core motivation, project planning, and development environments for the USD/JPY trading system. Powered by the **Hindsight AI Memory System**, this single-pair project (**USD/JPY**) serves as the foundation for testing, priming, and validation before scaling to other currency pairs.

For the comprehensive roadmap, see the [Master High-Level Plan](file:///c:/Users/106761/Desktop/trading_research/home_trading_project/Vin_USD_JPY_workspace/1_tentaive_plans/higher_level_planning.md).

---

## 📌 Tool Evaluation Focus (from [github_tools.md](file:///c:/Users/106761/Desktop/trading_research/home_trading_project/Vin_USD_JPY_workspace/1_tentaive_plans/github_tools.md))
Here are the three categories of tools/repositories we are going through:
1. **Price data fetchers**
2. **News data fetchers**
3. **Repos which will analyze the news** (We will understand in depth how AI is being used in these)

---

## 1. Data Collection & Agent Skills Integration Workflow

To build a modular and scalable trading framework, data collection is decoupled from core agent logic. By standardizing raw data ingestion via a **Model Context Protocol (MCP)** server or shared utility libraries, we ensure that the agents' skills remain agnostic of the underlying asset.

```mermaid
graph TD
    %% Styling
    classDef default fill:#1E293B,stroke:#475569,stroke-width:1px,color:#F8FAFC;
    classDef highlight fill:#0F766E,stroke:#14B8A6,stroke-width:2px,color:#F8FAFC;
    classDef library fill:#1E3A8A,stroke:#3B82F6,stroke-width:1.5px,color:#F8FAFC;

    subgraph RawData ["Raw Data Sources"]
        A1["Broker Price Feeds<br/>(e.g., OANDA / Dukascopy)"]
        A2["Economic Calendar API<br/>(e.g., Forex Factory / Investing.com)"]
        A3["Macro Indexes & spreads<br/>(e.g., DXY / US10Y-JP10Y Spread)"]
    end

    subgraph AccessLayer ["Standardized Access Layer"]
        B["MCP Server / Utility Library"]:::library
    end

    subgraph AgentSystem ["AI Trading Agents"]
        C["Agent Skills Interface"]:::highlight
        D["Hindsight Vector Memory"]
        E["Trading Decisions Engine"]
    end

    A1 --> B
    A2 --> B
    A3 --> B
    
    B -->|Expose Standardized API| C
    C -->|Query Data / Generate Features| E
    D <-->|Recall Experiences / Reflect| E
```

### Data Workflow:
1. **Identify Data Sources**: Connect to broker price APIs (OHLCV) and economic/macro feeds.
2. **Standardize using MCP/Libraries**: Wrap the data adapters in a clean abstraction layer, making data retrieval functions generic and reusable for any future currency pair.
3. **Register Agent Skills**: Expose data retrieval and technical indicators to the AI agents as tool execution skills.

---

## 2. Project Environments (Bird's-Eye View)

The system operates across two separate, distinct environments:

```mermaid
stateDiagram-v2
    state "Phase 1: Before Live Trading (Research & Backtest)" as P1 {
        [*] --> HistoricalDataCollection : Assemble 1y Data
        HistoricalDataCollection --> ModelBuilding : Resampling & Feature Eng
        ModelBuilding --> HindsightPriming : Feed Historical Experiences
        HindsightPriming --> StrategyValidation : Run Backtest & Confirm Edge
    }

    state "Phase 2: After Live Trading (Production & Learn)" as P2 {
        state "Live Execution" as live
        state "Continuous Ingestion" as ingest
        state "Asynchronous Learning" as learn

        [*] --> live
        live --> ingest : Real-time Feed
        ingest --> learn : Store Trade Results
        learn --> live : Update Mental Models
    }

    P1 --> P2 : Validation Go/No-Go Check Passed
```

* **Before Live Trading (Phase 1)**: Focuses on establishing a database from historical data, modeling news and price behavior, training/priming agents with historical experiences, and performing walk-forward backtests.
* **After Live Trading (Phase 2)**: *To be detailed once Phase 1 is complete.* Focuses on real-time ingestion, trade execution, live performance tracking, and automated continuous learning loops.

---

## 3. "Before Live Trading" Core Workflow & Pipeline

The sequence below outlines the step-by-step pipeline for the "Before Live Trading" environment, including the key decision point on where to integrate volume-based analysis.

```mermaid
flowchart TD
    %% Styling
    classDef startNode fill:#0F766E,stroke:#14B8A6,color:#FFF;
    classDef normalNode fill:#1E293B,stroke:#475569,color:#FFF;
    classDef decisionNode fill:#B45309,stroke:#F59E0B,color:#FFF;
    
    Step1["1. Gather USD/JPY Data<br/>(Price, News, Macro Context)"]:::startNode --> Step2["2. Multi-Timeframe Resampling<br/>(Aggregate 1m to Higher Timeframes)"]:::normalNode
    Step2 --> Step3["3. Agentic News Behavior Modeling<br/>(Analyze News Sensitivity vs. Price)"]:::normalNode
    
    Step3 --> Dec1{"Decision:<br/>Where to integrate Volume?"}:::decisionNode
    
    Dec1 -->|Option A: Integrate in Step 3| Step3V["Step 3 Add-on: News + Price + Volume Sensitivity"]:::normalNode
    Dec1 -->|Option B: Integrate in Step 5| Step5V["Step 5 Add-on: Dedicated Volume Strategy Extension"]:::normalNode

    Step3V --> Step4["4. Technical Strategy Formulation<br/>(VWAP, RSI, ATR Integration)"]:::normalNode
    Step5V --> Step4
    
    Step4 --> Step5["5. Volume Indicator Strategy Extension"]:::normalNode
    Step3V --> Step6["6. Hindsight Priming<br/>(Load 1y Historical Experiences)"]:::normalNode
    Step5 --> Step6
    
    Step6 --> Step7["7. Mental Model Generation<br/>(Reflect to Synthesize Beliefs)"]:::normalNode
    Step7 --> Step8["8. Walk-Forward Backtesting<br/>(Validate Strategy Performance)"]:::normalNode
```

### Detailed Execution Steps:

1. **Gather USD/JPY Historical Data**
   * Create database tables based on [Tables Needed V1](file:///c:/Users/106761/Desktop/trading_research/home_trading_project/Vin_USD_JPY_workspace/1_tentaive_plans/tables_needed_V1.md) and [Tables Needed V2](file:///c:/Users/106761/Desktop/trading_research/home_trading_project/Vin_USD_JPY_workspace/1_tentaive_plans/tables_needed_V2.md) (focusing on `price_data`, `news_events`, and `macro_context`).
   * Interface with chosen data APIs (e.g., OANDA or Dukascopy) to fetch historical records.
2. **Implement Multi-Timeframe Aggregations**
   * Create Resampling/Aggregation functions to generate higher timeframes (5m, 15m, 1h, 4h, Daily) from raw 1-minute (1m) tick data.
3. **Model Agentic Behavior & News Sensitivity**
   * Classify how USD/JPY price actions respond to macro calendar events (surprise magnitude, direction, news tiers).
4. **Formulate Trading Strategies & Tools**
   * Integrate standard indicators like **VWAP**, **RSI**, and **ATR** as tools within the agent's action space.
5. **Evaluate Volume Analysis Timing (Planning Decision)**
   * *Decision Point:* Choose whether to integrate volume profiles during Step 3 (modeling behavior) or Step 5 (as a dedicated technical filter extension).
6. **Execute Hindsight Priming (Historical Ingestion)**
   * Feed 1 year of trade outcomes, historical setups, macro regimes, and news reactions into the Hindsight vector store.
7. **Generate Agentic Mental Models**
   * Trigger the Reflect engine to synthesize the ingested experiences into structured trading beliefs and rules.
8. **Conduct Walk-Forward Backtesting**
   * Run backtests across the historical timeline to validate overall strategy profitability, drawdown characteristics, and accuracy of memory-assisted decisions.

---