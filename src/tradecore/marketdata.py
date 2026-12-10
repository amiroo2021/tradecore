"""Pure candle normalization and aggregation; no venue clients or network."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence


def _extract_ts_ms(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        ts = int(value)
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
            ts = int(text)
        else:
            try:
                if text.endswith("Z"):
                    text = text[:-1] + "+00:00"
                dt = datetime.fromisoformat(text)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return int(dt.timestamp() * 1000)
            except ValueError:
                return None
    if ts > 10_000_000_000_000_000:  # ns
        return ts // 1_000_000
    if ts > 10_000_000_000_000:  # µs
        return ts // 1000
    if ts > 10_000_000_000:  # ms
        return ts
    return ts * 1000


def normalize_candle(time_ms: Any, open_: Any, high: Any, low: Any, close: Any, volume: Any = 0) -> Dict[str, Any]:
    ts = _extract_ts_ms(time_ms)
    if ts is None:
        raise ValueError("invalid candle timestamp")
    return {
        "time": int(ts),
        "open": float(open_),
        "high": float(high),
        "low": float(low),
        "close": float(close),
        "volume": float(volume or 0),
    }


def finalize_candles(rows: Sequence[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        try:
            candle = normalize_candle(
                row.get("time"), row.get("open"), row.get("high"), row.get("low"), row.get("close"), row.get("volume", 0)
            )
        except Exception:
            continue
        if candle["time"] in seen:
            continue
        seen.add(candle["time"])
        out.append(candle)
    out.sort(key=lambda x: x["time"])
    if limit > 0:
        out = out[-limit:]
    return out


SUPPORTED_TFS = {"1m", "5m", "15m", "30m", "1h", "4h", "1D"}
_TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1D": 86400}


def _resample_1m(rows: Sequence[Dict[str, Any]], target_sec: int, limit: int) -> List[Dict[str, Any]]:
    if target_sec <= 60:
        return finalize_candles(rows, limit)
    bucket_ms = target_sec * 1000
    buckets: Dict[int, Dict[str, Any]] = {}
    for raw in rows:
        try:
            c = normalize_candle(raw.get("time"), raw.get("open"), raw.get("high"), raw.get("low"), raw.get("close"), raw.get("volume", 0))
        except Exception:
            continue
        b = (c["time"] // bucket_ms) * bucket_ms
        existing = buckets.get(b)
        if existing is None:
            buckets[b] = {"time": b, "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"], "volume": c["volume"]}
        else:
            existing["high"] = max(existing["high"], c["high"])
            existing["low"] = min(existing["low"], c["low"])
            existing["close"] = c["close"]
            existing["volume"] += c["volume"]
    return finalize_candles(list(buckets.values()), limit)

def _scaled_float(value: Any, scale: float) -> float:
    return float(value) / scale
