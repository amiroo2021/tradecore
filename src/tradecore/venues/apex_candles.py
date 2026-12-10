"""Apex public candle request policy; the product supplies transport and clock."""
from __future__ import annotations
import urllib.parse
from typing import Any, Dict, List, Optional
from .. import candle_payloads as _payloads
from ..marketdata import _TF_SECONDS, normalize_candle, finalize_candles
from ..candle_read import _apex_interval


def symbol_meta(symbol: str, *, read, base: str = "https://omni.apex.exchange") -> Dict[str, Any] | None:
    sym = str(symbol or "").strip().upper()
    if not sym:
        return None
    payload = read(f"{base.rstrip('/')}/api/v3/symbols", timeout=20)
    contracts = (((payload or {}).get("data") or {}).get("contractConfig") or {}).get("perpetualContract")
    if not isinstance(contracts, list):
        return None
    normalized = sym.replace("-", "").replace("/", "").replace("_", "")
    for row in contracts:
        if not isinstance(row, dict):
            continue
        native = str(row.get("symbol") or row.get("symbolDisplayName") or row.get("crossSymbolName") or "").strip().upper()
        native_norm = native.replace("-", "").replace("/", "").replace("_", "")
        if sym == native or normalized == native_norm:
            return row
    return None


def fetch_apex(symbol: str, tf: str, limit: int = 300, *, read, lookup, now, base: str = "https://omni.apex.exchange") -> List[Dict[str, Any]]:
    if tf not in _TF_SECONDS:
        raise ValueError("UNSUPPORTED_TIMEFRAME")
    sym = str(symbol or "").strip().upper()
    if not sym:
        raise RuntimeError("CANDLES_UNAVAILABLE: Apex symbol missing")
    # Apex upstream publishes contract metadata for ~138 instruments via
    # /api/v3/symbols, but many actively-traded instruments (NVDA, QQQ,
    # AAPL, XYZ100, BRENTOIL, ...) have working kline endpoints without
    # a matching contract metadata row. Treat the metadata lookup as a
    # HINT for resolving alternate symbol forms (crossSymbolName /
    # symbolDisplayName) rather than a gate — if metadata is missing or
    # its resolved wire_symbol fails, fall back to the user's symbol
    # verbatim and let the upstream decide.
    meta = None
    try:
        meta = lookup(sym, base=base)
    except Exception:
        meta = None
    candidates: List[str] = []
    if meta:
        for k in ("crossSymbolName", "symbolDisplayName", "symbol"):
            v = str(meta.get(k) or "").strip().upper()
            if v:
                candidates.append(v)
    if sym not in candidates:
        candidates.append(sym)
    if not candidates:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Apex symbol missing for {symbol}")
    interval = _apex_interval(tf)
    count = max(1, min(int(limit), 200))
    end_s = int(now())
    start_s = max(0, end_s - count * _TF_SECONDS[tf])
    last_err: Optional[Exception] = None
    for wire_symbol in candidates:
        params = {
            "symbol": wire_symbol,
            "interval": interval,
            "start": str(start_s),
            "end": str(end_s),
            "limit": str(count),
        }
        data = read(f"{base.rstrip('/')}/api/v3/klines?{urllib.parse.urlencode(params)}", timeout=30)
        out = _payloads.apex_rows(data, wire_symbol=wire_symbol, normalize=normalize_candle)
        if out:
            return finalize_candles(out, limit)
        last_err = RuntimeError(f"Apex returned no klines for {wire_symbol}")
    if last_err:
        raise last_err
    raise RuntimeError(f"CANDLES_UNAVAILABLE: Apex returned no klines for {symbol}")
