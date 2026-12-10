"""Stateless candle result processing shared by the products.

Transport selection, credentials, caches and the mutable fetch registry belong
with their owner; callers pass the collaborators they resolved for this read.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping


def _apex_interval(tf: str) -> str:
    return {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60", "2h": "120", "4h": "240", "6h": "360", "12h": "720", "1D": "D", "1W": "W", "1M": "M"}[tf]


def _qfex_resolution(tf: str) -> str:
    return {"1m": "1MIN", "5m": "1MIN", "15m": "1MIN", "30m": "1MIN", "1h": "1HOUR", "4h": "1HOUR", "1D": "1DAY"}[tf]


def _rise_symbol(raw_market_name: Any) -> str:
    market_name = str(raw_market_name or "").strip().upper()
    if "/" in market_name:
        market_name = market_name.split("/", 1)[0]
    if "-" in market_name:
        market_name = market_name.split("-", 1)[0]
    if "_" in market_name:
        market_name = market_name.split("_", 1)[0]
    return market_name.strip().upper() or "UNKNOWN"


def _hibachi_market_symbol(symbol: str) -> str:
    text = str(symbol or "").strip().upper()
    if not text:
        raise RuntimeError("CANDLES_UNAVAILABLE: Empty Hibachi symbol")
    if text.endswith("-P"):
        text = text[:-2]
    if ":" in text:
        text = text.split(":", 1)[1]
    if "/" in text:
        return text
    # Preserve native base symbols like HYPE/BTC/ETH and map to Hibachi perp form.
    return f"{text}/USDT-P"


def _normalize_candle_time_units(candles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize candle ``time`` values to UTC seconds, dedupe, and sort ascending.

    Some exchanges (Apex) return ``time`` in milliseconds while Hyperliquid
    and most others return seconds. Mixing units makes the Lightweight
    Charts v4.2 chart silently blank because it interprets the 13-digit
    value as seconds-since-epoch, putting every bar ~58k years in the
    future.

    The historical cutoff is strictly greater than 1_000_000_000_000.
    Divide by 1000 at most three times. Keep the first valid bar at each
    normalized time, including any unrecognized fields on that bar.

    Returns a NEW list with normalized candles; invalid rows are dropped.
    """
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for c in candles or []:
        if not isinstance(c, Mapping):
            continue
        try:
            t = int(round(float(c.get("time"))))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        # Keep the existing strict cutoff and cap of three divisions.
        for _ in range(3):
            if t <= 1_000_000_000_000:  # <= year 33658 in seconds; below ms territory
                break
            t = t // 1000
        if t <= 0:
            continue
        # All four prices must parse as finite floats.
        try:
            o = float(c.get("open"))  # type: ignore[arg-type]
            h = float(c.get("high"))  # type: ignore[arg-type]
            l = float(c.get("low"))   # type: ignore[arg-type]
            cl = float(c.get("close"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(cl)):
            continue
        if t in seen:
            continue
        seen.add(t)
        merged = dict(c)
        merged["time"] = t
        merged["open"] = o
        merged["high"] = h
        merged["low"] = l
        merged["close"] = cl
        out.append(merged)
    out.sort(key=lambda r: r.get("time") or 0)
    return out


def candle_error_class(error_message: str) -> str:
    msg = (error_message or "").upper()
    if msg.startswith("UNSUPPORTED_CANDLES"):
        return "UNSUPPORTED_CANDLES"
    if msg.startswith("UNSUPPORTED_TIMEFRAME"):
        return "UNSUPPORTED_TIMEFRAME"
    if msg.startswith("CANDLES_UNAVAILABLE"):
        return "CANDLES_UNAVAILABLE"
    return "CANDLES_UPSTREAM_ERROR"


def minute_trade_bars(trades):
    """Aggregate deduplicated trades in timestamp/ID order into millisecond minute bars."""
    rows = sorted(trades, key=lambda r: (int(r["time"]), str(r.get("id") or "")))
    buckets: Dict[int, Dict[str, Any]] = {}
    for trade in rows:
        ts = int(trade["time"])
        bucket = (ts // 60_000) * 60_000
        size = float(trade["volume"])
        price = float(trade["close"])
        existing = buckets.get(bucket)
        if existing is None:
            buckets[bucket] = {"time": bucket, "open": price, "high": price, "low": price, "close": price, "volume": size}
        else:
            existing["high"] = max(existing["high"], price)
            existing["low"] = min(existing["low"], price)
            existing["close"] = price
            existing["volume"] += size
    candles = list(buckets.values())
    candles.sort(key=lambda x: x["time"])
    return candles


def fetch_for_exchange(exchange: str, symbol: str, tf: str, limit: int = 300, *, account: str = "", fetchers, unsupported_reasons) -> List[Dict[str, Any]]:
    ex = str(exchange or "").strip().lower()
    fn = fetchers.get(ex)
    if fn is None:
        raise RuntimeError(f"UNSUPPORTED_CANDLES: {unsupported_reasons.get(ex, 'No native candle adapter registered.')}")
    if ex == "binance":
        market = "futures" if str(account).lower() in {"futures", "future", "perp", "perps"} else "spot"
        rows = fn(symbol, tf, limit=limit, market=market)
    elif ex == "perpl":
        rows = fn(symbol, tf, limit=limit, account=account)
    else:
        rows = fn(symbol, tf, limit=limit)
    # Generic upstream-error guard: if a fetcher returned a non-list
    # (e.g. an error envelope dict from the upstream), raise so the
    # handle_candles_operation layer can surface a CANDLES_UPSTREAM_ERROR
    # instead of a silent success=true / count=0.
    if not isinstance(rows, list):
        msg = ""
        if isinstance(rows, dict):
            msg = (
                str(rows.get("msg") or rows.get("error") or rows.get("message") or "")
                or f"Upstream returned non-list body (keys={sorted(rows.keys())[:5]})"
            )
            code = rows.get("code") or rows.get("status")
            if isinstance(code, (int, float)) and code != 0:
                msg = f"Upstream error code={int(code)}: {msg}"
        else:
            msg = f"Upstream returned non-list body (type={type(rows).__name__})"
        raise RuntimeError(f"CANDLES_UPSTREAM_ERROR: {msg[:240]}")
    return rows


def handle_candles_operation(exchange_name: str, account: str, request: Dict[str, Any], *, read, timeframes, normalize, make_failure, make_success):
    symbol = str(request.get("symbol") or request.get("native_symbol") or "").strip()
    interval = str(request.get("interval") or request.get("tf") or request.get("timeframe") or "15m").strip()
    try:
        limit = int(request.get("limit") or 300)
    except (TypeError, ValueError):
        limit = 300
    if not symbol:
        return make_failure(operation="candles", exchange=exchange_name, account=account, code="MISSING_SYMBOL", message="symbol is required for candles.")
    if interval not in timeframes:
        return make_failure(operation="candles", exchange=exchange_name, account=account, code="UNSUPPORTED_TIMEFRAME", message=f"Timeframe {interval!r} is not supported.")
    try:
        candles = read(exchange_name, symbol, interval, limit, account=account)
    except ValueError as exc:
        if str(exc) == "UNSUPPORTED_TIMEFRAME":
            return make_failure(operation="candles", exchange=exchange_name, account=account, code="UNSUPPORTED_TIMEFRAME", message=f"Timeframe {interval!r} is not supported on {exchange_name}.")
        return make_failure(operation="candles", exchange=exchange_name, account=account, code="CANDLE_ERROR", message=str(exc)[:240])
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if msg.startswith("UNSUPPORTED_CANDLES:"):
            code = "UNSUPPORTED_CANDLES"
            user_msg = msg.split(":", 1)[1].strip()
        elif msg.startswith("CANDLES_UNAVAILABLE:"):
            code = "CANDLES_UNAVAILABLE"
            user_msg = msg.split(":", 1)[1].strip()
        elif "HTTP Error" in msg or "url:" in msg.lower() or "forbidden" in msg.lower() or "empty rise candles" in msg.lower():
            code = "CANDLES_UNAVAILABLE"
            user_msg = f"Candles unavailable for {symbol} on {exchange_name}."
        else:
            code = "CANDLES_UPSTREAM_ERROR"
            user_msg = msg[:240]
        if "HTTP Error" in user_msg or "url:" in user_msg.lower():
            user_msg = f"Candles unavailable for {symbol} on {exchange_name}."
        return make_failure(operation="candles", exchange=exchange_name, account=account, code=code, message=user_msg or f"Candles unavailable for {symbol} on {exchange_name}.")
    return make_success(
        operation="candles",
        exchange=exchange_name,
        account=account,
        data={
            "candles": normalize(candles),
            "symbol": symbol,
            "interval": interval,
            "source": "native",
            "count": len(candles),
        },
    )
