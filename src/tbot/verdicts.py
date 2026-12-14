"""
tbot.verdicts – Verdict persistence and snapshot creation.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from tbot.db import Database

logger = logging.getLogger(__name__)


def save_indicator_snapshot(
    db: Database,
    symbol: str,
    timeframe: str,
    formula_outputs: dict[str, Any],
) -> dict:
    """Persist a snapshot of computed indicators for a symbol and return the record ID."""
    row_id = db.save_indicator_snapshot(symbol, timeframe, formula_outputs)
    logger.info("Saved indicator snapshot %d for %s/%s", row_id, symbol, timeframe)
    return {"snapshot_id": row_id, "symbol": symbol, "timeframe": timeframe}


def _validate_verdict_fields(verdict: str, confidence: float) -> None:
    """Validate verdict label and confidence score."""
    if verdict not in ("BUY", "HOLD", "SELL"):
        raise ValueError(f"verdict must be BUY, HOLD, or SELL; got '{verdict}'")
    if not (0.0 <= confidence <= 1.0):
        raise ValueError(f"confidence must be between 0 and 1; got {confidence}")


def save_verdict(
    db: Database,
    symbol: str,
    timeframe: str,
    verdict: str,
    confidence: float,
    reasoning: str,
    formula_outputs: dict[str, Any],
    news_citations: list[dict[str, Any]],
    position_context: str = "",
) -> dict:
    """Persist a BUY/HOLD/SELL verdict with full evidence chain."""
    _validate_verdict_fields(verdict, confidence)

    row_id = db.save_verdict(
        symbol=symbol,
        timeframe=timeframe,
        verdict=verdict,
        confidence=confidence,
        reasoning=reasoning,
        formula_outputs=formula_outputs,
        news_citations=news_citations,
        position_context=position_context,
    )
    logger.info(
        "Saved verdict %d: %s %s (confidence=%.2f)",
        row_id, verdict, symbol, confidence,
    )
    return {
        "verdict_id": row_id,
        "symbol": symbol,
        "verdict": verdict,
        "confidence": confidence,
        "timeframe": timeframe,
    }


def save_verdicts_batch(
    db: Database,
    verdicts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate and persist multiple trading verdicts in a single transaction."""
    if not verdicts:
        return []

    normalized: list[dict[str, Any]] = []
    for item in verdicts:
        verdict_val = str(item["verdict"]).upper().strip()
        conf_val = float(item["confidence"])
        _validate_verdict_fields(verdict_val, conf_val)
        normalized.append({
            "symbol": str(item["symbol"]).upper().strip(),
            "timeframe": str(item["timeframe"]),
            "verdict": verdict_val,
            "confidence": conf_val,
            "reasoning": str(item["reasoning"]),
            "formula_outputs": item["formula_outputs"],
            "news_citations": item["news_citations"],
            "position_context": str(item.get("position_context", "")),
        })

    row_ids = db.save_verdicts_batch(normalized)
    out: list[dict[str, Any]] = []
    for row_id, v in zip(row_ids, normalized):
        out.append({
            "verdict_id": row_id,
            "symbol": v["symbol"],
            "verdict": v["verdict"],
            "confidence": v["confidence"],
            "timeframe": v["timeframe"],
        })
    logger.info("Batch saved %d verdicts", len(out))
    return out


def get_verdicts(
    db: Database,
    symbol: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Retrieve stored verdicts, optionally filtered by symbol."""
    if symbol:
        rows = db.execute(
            "SELECT * FROM verdicts WHERE symbol = ? ORDER BY created_at DESC LIMIT ?",
            (symbol.upper(), limit),
        )
    else:
        rows = db.execute(
            "SELECT * FROM verdicts ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
    # Parse JSON fields
    for r in rows:
        for jf in ("formula_outputs_json", "news_citations_json"):
            if r.get(jf):
                try:
                    r[jf] = json.loads(r[jf])
                except (json.JSONDecodeError, TypeError):
                    pass
    return rows


def get_indicator_snapshots(
    db: Database,
    symbol: str | None = None,
    limit: int = 20,
) -> list[dict]:
    """Retrieve stored indicator snapshots."""
    if symbol:
        rows = db.execute(
            "SELECT * FROM indicator_snapshots WHERE symbol = ? ORDER BY created_at DESC LIMIT ?",
            (symbol.upper(), limit),
        )
    else:
        rows = db.execute(
            "SELECT * FROM indicator_snapshots ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
    for r in rows:
        if r.get("formula_outputs_json"):
            try:
                r["formula_outputs_json"] = json.loads(r["formula_outputs_json"])
            except (json.JSONDecodeError, TypeError):
                pass
    return rows
