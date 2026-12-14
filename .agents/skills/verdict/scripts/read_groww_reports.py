"""Zero-dependency reader for Groww portfolio reports in /root/storage/downloads/Groww_reports."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

DEFAULT_REPORTS_DIR = Path("/root/storage/downloads/Groww_reports")
DEFAULT_DB_PATH = Path("tbot.db")
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _read_xlsx_rows(path: Path) -> list[list[list[str | None]]]:
    """Return all worksheets as lists of rows (cell values as strings or None)."""
    with zipfile.ZipFile(path) as zf:
        strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("s:si", NS):
                strings.append(
                    "".join(t.text or "" for t in si.iter(f"{{{NS['s']}}}t"))
                )

        sheets = sorted(
            n for n in zf.namelist()
            if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        all_sheets: list[list[list[str | None]]] = []
        for sheet_name in sheets:
            sroot = ET.fromstring(zf.read(sheet_name))
            rows: list[list[str | None]] = []
            for row in sroot.findall(".//s:sheetData/s:row", NS):
                vals: list[str | None] = []
                for cell in row.findall("s:c", NS):
                    ctype = cell.attrib.get("t")
                    val_el = cell.find("s:v", NS)
                    if val_el is None:
                        is_el = cell.find("s:is", NS)
                        val = (
                            "".join(x.text or "" for x in is_el.iter(f"{{{NS['s']}}}t"))
                            if is_el is not None
                            else None
                        )
                    elif ctype == "s":
                        val = strings[int(val_el.text)]
                    else:
                        val = val_el.text
                    vals.append(val)
                if any(v is not None and str(v).strip() != "" for v in vals):
                    rows.append(vals)
            all_sheets.append(rows)
        return all_sheets


def _pick_latest(paths: list[Path]) -> Path | None:
    """Pick the newest report file using embedded YYYY-MM-DD dates, then mtime."""
    if not paths:
        return None

    def _key(p: Path) -> tuple[str, float]:
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", p.name)
        return (dates[-1] if dates else "", p.stat().st_mtime)

    return max(paths, key=_key)


def _to_float(val: str | None) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return round(float(val), 4)
    except ValueError:
        return None


def _resolve_isins(db_path: Path, isins: list[str]) -> dict[str, dict[str, str]]:
    if not isins or not db_path.exists():
        return {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        placeholders = ",".join("?" for _ in isins)
        rows = conn.execute(
            f"""
            SELECT isin, tradingsymbol, name, instrument_type
            FROM instruments
            WHERE isin IN ({placeholders}) AND segment = 'NSE_EQ'
            """,
            isins,
        ).fetchall()
        return {
            r[0]: {
                "symbol": r[1],
                "yahoo_ticker": f"{r[1]}.NS",
                "instrument_name": r[2],
                "instrument_type": r[3],
            }
            for r in rows
        }
    finally:
        conn.close()


def parse_stock_holdings(xlsx_path: Path, db_path: Path) -> dict[str, Any]:
    sheets = _read_xlsx_rows(xlsx_path)
    rows = sheets[0] if sheets else []

    as_of = None
    summary: dict[str, float | None] = {}
    holdings: list[dict[str, Any]] = []
    in_table = False

    for row in rows:
        first = (row[0] or "").strip() if row else ""
        if first.lower().startswith("holdings statement for stocks"):
            as_of = first
            continue
        if first in ("Invested Value", "Closing Value", "Unrealised P&L") and len(row) >= 2:
            summary[first.lower().replace(" ", "_").replace("&", "n")] = _to_float(row[1])
            continue
        if first == "Stock Name":
            in_table = True
            continue
        if in_table and len(row) >= 8:
            isin = (row[1] or "").strip()
            if not isin:
                continue
            holdings.append({
                "stock_name": first,
                "isin": isin,
                "quantity": _to_float(row[2]),
                "avg_buy_price": _to_float(row[3]),
                "buy_value": _to_float(row[4]),
                "closing_price": _to_float(row[5]),
                "closing_value": _to_float(row[6]),
                "unrealised_pnl": _to_float(row[7]),
            })

    isin_map = _resolve_isins(db_path, [h["isin"] for h in holdings])
    for h in holdings:
        resolved = isin_map.get(h["isin"])
        h["symbol"] = resolved["symbol"] if resolved else None
        h["yahoo_ticker"] = resolved["yahoo_ticker"] if resolved else None

    return {
        "file": str(xlsx_path),
        "as_of": as_of,
        "summary": summary,
        "holdings": holdings,
    }


def parse_mf_summary(xlsx_path: Path) -> dict[str, Any]:
    sheets = _read_xlsx_rows(xlsx_path)
    rows = sheets[0] if sheets else []
    summary: dict[str, str | None] = {}
    as_of = None
    for idx, row in enumerate(rows):
        first = (row[0] or "").strip() if row else ""
        if first.startswith("HOLDINGS AS ON"):
            as_of = first
        if first == "Total Investments" and idx + 1 < len(rows):
            vals = rows[idx + 1]
            for k, v in zip(row, vals):
                if k:
                    summary[k] = v
    return {"file": str(xlsx_path), "as_of": as_of, "summary": summary}


def main() -> None:
    parser = argparse.ArgumentParser(description="Read latest Groww portfolio reports.")
    parser.add_argument("--dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    rdir: Path = args.dir
    if not rdir.exists():
        raise SystemExit(f"Groww reports directory not found: {rdir}")

    stock_candidates = list(rdir.glob("Stocks_Holdings_Statement*.xlsx")) + list(
        (rdir / "Stocks_Holdings_Statement").glob("Stocks_Holdings_Statement*.xlsx")
    )
    latest_stocks = _pick_latest(stock_candidates)
    latest_mf = _pick_latest(list((rdir / "holdings_reports").glob("Holdings_Statement*.xlsx")))
    latest_pnl = _pick_latest(list((rdir / "stocks_pnl_report").glob("Stocks_PnL_Report*.xlsx")))
    latest_orders = _pick_latest(list((rdir / "stocks_order_history").glob("Stocks_Order_History*.xlsx")))

    out: dict[str, Any] = {
        "reports_dir": str(rdir),
        "stock_holdings": parse_stock_holdings(latest_stocks, args.db) if latest_stocks else None,
        "mutual_funds_summary": parse_mf_summary(latest_mf) if latest_mf else None,
        "latest_pnl_report": str(latest_pnl) if latest_pnl else None,
        "latest_order_history": str(latest_orders) if latest_orders else None,
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
