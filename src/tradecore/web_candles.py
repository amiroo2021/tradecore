"""Read browser candles from the selected desk, without native HTTP or credentials."""
from typing import Any, Dict

SUPPORTED_TFS = ("1m", "5m", "15m", "30m", "1h", "4h", "1D")


def fetch_candles(exchange: str, account: str, symbol: str, tf: str, limit: int = 300, *, desk=None, desk_factory=None) -> Dict[str, Any]:
    return read_with_timeframes(exchange, account, symbol, tf, limit, desk=desk, desk_factory=desk_factory,
                                supported_tfs=SUPPORTED_TFS)


def read_with_timeframes(exchange: str, account: str, symbol: str, tf: str, limit: int = 300, *, desk=None, desk_factory=None, supported_tfs) -> Dict[str, Any]:
    """Return {success, candles, ...} via TradeDesk agent ``candles`` operation.

    Exchange-specific HTTP/symbol logic lives in agents + ``plugins.trade.candles``.
    WebTrade must not grow a per-venue if/elif switch here.
    """
    ex = str(exchange or "").strip().lower()
    tf_n = str(tf or "").strip()
    if tf_n not in supported_tfs:
        return {
            "success": False,
            "error": {
                "code": "UNSUPPORTED_TIMEFRAME",
                "message": f"Timeframe {tf_n!r} is not supported.",
            },
            "candles": [],
        }
    try:
        if desk is None:
            desk = desk_factory()
        caps = desk.capabilities(ex) if ex in desk.list_exchanges() else []
        if "candles" not in (caps or []):
            return {
                "success": False,
                "error": {
                    "code": "UNSUPPORTED_CANDLES",
                    "message": f"Candles unavailable for {symbol} on {ex}.",
                },
                "candles": [],
                "exchange": ex,
                "symbol": symbol,
                "timeframe": tf_n,
            }
        resp = desk.execute(
            {
                "operation": "candles",
                "exchange": ex,
                "account": account,
                "symbol": symbol,
                "interval": tf_n,
                "limit": limit,
            }
        )
        if not getattr(resp, "success", False):
            err = getattr(resp, "error", None)
            code = getattr(err, "code", None) or "CANDLES_UNAVAILABLE"
            msg = getattr(err, "message", None) or f"Candles unavailable for {symbol} on {ex}."
            msg_s = str(msg)
            # Never surface Phase-1 leftovers or raw HTTP URLs.
            if "Phase 1" in msg_s:
                msg_s = f"Candles unavailable for {symbol} on {ex}."
            if "url:" in msg_s.lower() or "HTTP Error" in msg_s or "forbidden" in msg_s.lower() or "empty rise candles" in msg_s.lower() or "python-multipart" in msg_s.lower() or "form data requires" in msg_s.lower():
                code = "CANDLES_UNAVAILABLE"
                msg_s = f"Candles unavailable for {symbol} on {ex}."
            elif str(code) == "CANDLES_UPSTREAM_ERROR":
                code = "CANDLES_UNAVAILABLE"
                msg_s = f"Candles unavailable for {symbol} on {ex}."
            return {
                "success": False,
                "error": {"code": str(code), "message": msg_s[:300]},
                "candles": [],
                "exchange": ex,
                "symbol": symbol,
                "timeframe": tf_n,
            }
        data = getattr(resp, "data", None) or {}
        candles = data.get("candles") if isinstance(data, dict) else None
        if not isinstance(candles, list):
            candles = []
        return {
            "success": True,
            "exchange": ex,
            "account": account,
            "symbol": symbol,
            "timeframe": tf_n,
            "candles": candles,
            "source": (data.get("source") if isinstance(data, dict) else None) or "native",
        }
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)[:300]
        if msg.startswith("CANDLES_UNAVAILABLE:"):
            code = "CANDLES_UNAVAILABLE"
            msg = msg.split(":", 1)[1].strip()
        elif "HTTP Error" in msg or "url:" in msg.lower() or "forbidden" in msg.lower() or "empty rise candles" in msg.lower() or "python-multipart" in msg.lower() or "form data requires" in msg.lower():
            code = "CANDLES_UNAVAILABLE"
            msg = f"Candles unavailable for {symbol} on {ex}."
        else:
            code = "CANDLE_ERROR"
        return {
            "success": False,
            "error": {"code": code, "message": msg},
            "candles": [],
            "exchange": ex,
            "symbol": symbol,
            "timeframe": tf_n,
        }
