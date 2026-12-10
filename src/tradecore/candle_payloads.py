"""Decode native market data payloads without venue discovery, transport or state.

The adapters deliberately retain their own field priorities, scales, malformed-row
policies and empty-result contracts. The product supplies its normalization seam.
"""
from __future__ import annotations

from typing import Any, Dict, List


def apex_rows(data, *, wire_symbol, normalize):
    rows: List[Any] = []
    if isinstance(data, dict):
        payload = data.get("data") or data.get("klines") or data.get("rows") or {}
        if isinstance(payload, dict):
            rows = (
                payload.get(wire_symbol)
                or payload.get(wire_symbol.replace("-", ""))
                or payload.get("klines")
                or payload.get("dataList")
                or payload.get("rows")
                or payload.get("data")
                or []
            )
        elif isinstance(payload, list):
            rows = payload
    elif isinstance(data, list):
        rows = data
    out: List[Dict[str, Any]] = []
    for row in rows:
        if isinstance(row, list) and len(row) >= 6:
            out.append(normalize(row[0], row[1], row[2], row[3], row[4], row[5]))
        elif isinstance(row, dict):
            out.append(normalize(row.get("start") or row.get("time") or row.get("t") or row.get("openTime"), row.get("open") or row.get("o"), row.get("high") or row.get("h"), row.get("low") or row.get("l"), row.get("close") or row.get("c"), row.get("volume") or row.get("v") or row.get("turnover") or 0))
    return out


def qfex_rows(data, *, normalize):
    rows = []
    if isinstance(data, dict):
        rows = data.get("candles") or []
        if not rows:
            for k in ("data", "rows", "result"):
                v = data.get(k)
                if isinstance(v, list):
                    rows = v
                    break
                if isinstance(v, dict):
                    rows = v.get("candles") or v.get("rows") or []
                    if rows:
                        break
    elif isinstance(data, list):
        rows = data
    out = []
    for row in rows:
        if isinstance(row, list) and len(row) >= 6:
            out.append(normalize(row[0], row[1], row[2], row[3], row[4], row[5]))
        elif isinstance(row, dict):
            started = row.get("startedAt") or row.get("time") or row.get("t") or row.get("openTime")
            out.append(normalize(started, row.get("open") or row.get("o"), row.get("high") or row.get("h"), row.get("low") or row.get("l"), row.get("close") or row.get("c"), row.get("baseTokenVolume") or row.get("volume") or row.get("v") or 0))
    return out


def pacifica_rows(data, *, sym, normalize):
    if not isinstance(data, dict):
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Unexpected Pacifica candle response for {sym}")
    rows = data.get("data")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Empty Pacifica candles for {sym}")
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            candle = normalize(
                row.get("t") or row.get("time") or row.get("startedAt"),
                row.get("o") or row.get("open"),
                row.get("h") or row.get("high"),
                row.get("l") or row.get("low"),
                row.get("c") or row.get("close"),
                row.get("v") or row.get("volume") or 0,
            )
        except Exception:
            continue
        out.append(candle)
    if not out:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Pacifica returned no usable candles for {sym}")
    return out


def nado_rows(data, *, symbol, normalize, scale):
    rows = data.get("candlesticks")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Empty Nado candles for {symbol}")
    out: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            ts = int(row.get("timestamp") or 0)
        except Exception:
            continue
        try:
            candle = normalize(
                ts * 1000 if ts < 10_000_000_000 else ts,
                scale(row.get("open_x18"), 10**18),
                scale(row.get("high_x18"), 10**18),
                scale(row.get("low_x18"), 10**18),
                scale(row.get("close_x18"), 10**18),
                scale(row.get("volume"), 10**18),
            )
        except Exception:
            continue
        out.append(candle)
    if not out:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Nado returned no usable candles for {symbol}")
    return out


def edgex_rows(payload, *, symbol, normalize):
    if not isinstance(payload, dict):
        raise RuntimeError(f"CANDLES_UNAVAILABLE: EdgeX returned unexpected payload for {symbol}")
    if str(payload.get("code") or "").upper() not in {"SUCCESS", "0"}:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: EdgeX rejected kline request for {symbol}")
    data = payload.get("data") or {}
    rows = data.get("dataList") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Empty EdgeX candles for {symbol}")
    candles: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            candles.append(
                normalize(
                    row.get("klineTime") or row.get("startTime") or row.get("time") or row.get("t"),
                    row.get("open") or row.get("o"),
                    row.get("high") or row.get("h"),
                    row.get("low") or row.get("l"),
                    row.get("close") or row.get("c"),
                    row.get("size") or row.get("value") or row.get("trades") or 0,
                )
            )
        except Exception:
            continue
    if not candles:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Parsed no usable EdgeX candles for {symbol}")
    return candles


def lighter_rows(payload, *, symbol, normalize):
    rows = payload.get("c") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Empty Lighter candles for {symbol}")
    candles: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            candles.append(
                normalize(
                    row.get("t") or row.get("time"),
                    row.get("o") or row.get("O") or row.get("open"),
                    row.get("h") or row.get("H") or row.get("high"),
                    row.get("l") or row.get("L") or row.get("low"),
                    row.get("c") or row.get("C") or row.get("close"),
                    row.get("v") or row.get("volume") or 0,
                )
            )
        except Exception:
            continue
    candles = [c for c in candles if c["time"] and c["close"]]
    if not candles:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Parsed no usable Lighter candles for {symbol}")
    return candles


def hibachi_rows(payload, *, symbol, normalize):
    rows = None
    if isinstance(payload, dict):
        rows = payload.get("klines") or payload.get("candles") or payload.get("data")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Empty Hibachi candles for {symbol}")
    candles: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            candles.append(
                normalize(
                    row.get("timestamp") or row.get("time") or row.get("t"),
                    row.get("open") or row.get("o"),
                    row.get("high") or row.get("h"),
                    row.get("low") or row.get("l"),
                    row.get("close") or row.get("c"),
                    row.get("volumeNotional") or row.get("volume") or row.get("v") or 0,
                )
            )
        except Exception:
            continue
    if not candles:
        raise RuntimeError(f"CANDLES_UNAVAILABLE: Parsed no usable Hibachi candles for {symbol}")
    return candles


def perpl_rows(rows, *, price_scale, normalize, scale):
    candles = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            o_raw = row.get("o") or row.get("open")
            h_raw = row.get("h") or row.get("high")
            l_raw = row.get("l") or row.get("low")
            c_raw = row.get("c") or row.get("close")
            candle = normalize(
                row.get("t") or row.get("time") or row.get("startedAt"),
                scale(o_raw, price_scale),
                scale(h_raw, price_scale),
                scale(l_raw, price_scale),
                scale(c_raw, price_scale),
                row.get("v") or row.get("volume") or 0,
            )
        except Exception:
            continue
        candles.append(candle)
    return candles


def rise_trades(payload, *, extract_ms):
    if not isinstance(payload, dict):
        raise RuntimeError("CANDLES_UNAVAILABLE: Rise trade-history response was not an object")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    if not isinstance(data, dict):
        raise RuntimeError("CANDLES_UNAVAILABLE: Rise trade-history missing data object")
    trades = data.get("trades")
    if not isinstance(trades, list):
        raise RuntimeError("CANDLES_UNAVAILABLE: Rise trade-history missing trades list")
    rows: List[Dict[str, Any]] = []
    for trade in trades:
        if not isinstance(trade, dict):
            continue
        ts = extract_ms(trade.get("time") or trade.get("timestamp"))
        if ts is None:
            continue
        try:
            price = float(trade.get("price"))
            size = float(trade.get("size"))
        except (TypeError, ValueError):
            continue
        if price <= 0 or size <= 0:
            continue
        rows.append({"id": str(trade.get("id") or ""), "time": ts, "open": price, "high": price, "low": price, "close": price, "volume": size})
    return rows
