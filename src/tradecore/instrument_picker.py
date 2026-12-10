"""Shared instrument candidate picker used by Telegram /trade and WebTrade.

Mirrors TradeWizard._build_priced_candidates / catalog ranking / market_price
enrichment so both surfaces show the same native symbols and prices for a
given (exchange, account, query). Does not invent venue instrument ids.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from tradecore.instruments import (
    INSTRUMENT_LOOKUP_INFRASTRUCTURE_ERRORS, candidate_symbol, is_instrument_lookup_unavailable,
    normalize_catalog, rank_catalog_candidates, symbol_search_hints,
)

logger = logging.getLogger(__name__)

# Single shared safety cap for Telegram /trade and WebTrade candidate chips.
# Must stay identical so both surfaces show the same native list (e.g. silver → 5).
INSTRUMENT_PICK_MAX = 5
# Back-compat aliases (same value — never diverge).
INSTRUMENT_PICK_MAX_TELEGRAM = INSTRUMENT_PICK_MAX
INSTRUMENT_PICK_MAX_TRADEMENU = INSTRUMENT_PICK_MAX


def list_instruments(
    desk: Any,
    exchange: str,
    account: str,
    *,
    query: Optional[str] = None,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    """Fetch venue instruments for ``account`` (never cross-account).

    When ``query`` is set it is forwarded so brokers with large catalogs
    (e.g. PUPrime 1400+ symbols) still return SOLUSD for \"SOL\" instead of
    only the first N alphabetical rows.
    """
    req: Dict[str, Any] = {
        "operation": "list_instruments",
        "exchange": exchange,
        "account": account,
        "limit": int(limit) if limit else 500,
    }
    q = str(query or "").strip()
    if q:
        req["query"] = q
        # Query path: enough room for prefix/substring variants.
        req["limit"] = max(int(limit or 0), 300)
    try:
        response = desk.execute(req)
    except Exception as exc:  # noqa: BLE001
        logger.warning("list_instruments failed: %s", exc)
        return []
    if not getattr(response, "success", False):
        return []
    data = getattr(response, "data", None)
    if not isinstance(data, dict):
        return []
    return normalize_catalog(data.get("instruments"))


def market_price_text(desk: Any, exchange: str, account: str, symbol: str) -> Optional[str]:
    try:
        response = desk.execute(
            {
                "operation": "market_price",
                "exchange": exchange,
                "account": account,
                "symbol": symbol,
            }
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("market_price(%s) failed: %s", symbol, exc)
        return None
    if not getattr(response, "success", False):
        return None
    candidates: List[Any] = []
    mp_obj = getattr(response, "market_price", None)
    if mp_obj is not None:
        if isinstance(mp_obj, dict):
            candidates.extend(
                [mp_obj.get("mark_price"), mp_obj.get("price"), mp_obj.get("last_external_price")]
            )
        else:
            candidates.extend(
                [
                    getattr(mp_obj, "mark_price", None),
                    getattr(mp_obj, "price", None),
                    getattr(mp_obj, "last_external_price", None),
                ]
            )
    data = getattr(response, "data", None)
    if isinstance(data, dict):
        candidates.extend([data.get("mark_price"), data.get("price"), data.get("mark")])
    for raw in candidates:
        if raw is None:
            continue
        text = str(raw).strip()
        if not text:
            continue
        try:
            dec = Decimal(text)
        except Exception:  # noqa: BLE001
            continue
        # Reject zero/negative — agents that coerce missing quotes to "0"
        # must not paint the picker as "ETHUSD · 0".
        if dec.is_finite() and dec > 0:
            return format(dec.normalize(), "f")
    return None


def enrich_candidate_prices(
    desk: Any,
    exchange: str,
    account: str,
    candidates: List[Dict[str, Any]],
    *,
    limit: int = INSTRUMENT_PICK_MAX_TELEGRAM,
    capabilities: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    caps = set(capabilities or [])
    supports_price = (not caps) or ("market_price" in caps)
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in candidates:
        sym = candidate_symbol(item)
        if not sym:
            continue
        key = sym.upper()
        if key in seen:
            continue
        seen.add(key)
        entry = dict(item) if isinstance(item, dict) else {"symbol": sym}
        entry["symbol"] = sym
        # Normalize native field for WebTrade / Telegram consumers.
        entry["native_symbol"] = sym
        if entry.get("display_name") in (None, ""):
            entry["display_name"] = sym
        if not entry.get("price") and supports_price:
            price = market_price_text(desk, exchange, account, sym)
            if price:
                entry["price"] = price
                entry["last_price"] = price
        elif entry.get("price") is not None:
            entry["last_price"] = entry.get("price")
        out.append(entry)
        if len(out) >= limit:
            break
    return out


def build_priced_candidates(
    desk: Any,
    exchange: str,
    account: str,
    requested: str,
    *,
    primary_native: Optional[str] = None,
    agent_candidates: Optional[List[Any]] = None,
    limit: int = INSTRUMENT_PICK_MAX_TELEGRAM,
    capabilities: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Same merge order as TradeWizard._build_priced_candidates."""
    caps = set(capabilities or [])
    if not caps:
        try:
            caps = set(desk.capabilities(exchange) or [])
        except Exception:  # noqa: BLE001
            caps = set()

    merged: List[Dict[str, Any]] = []
    seen: set[str] = set()

    def _push(sym: str, **extra: Any) -> None:
        key = sym.upper()
        if not sym or key in seen:
            return
        seen.add(key)
        row = {"symbol": sym, "native_symbol": sym}
        row.update({k: v for k, v in extra.items() if v is not None and v != ""})
        merged.append(row)

    if primary_native:
        _push(str(primary_native).strip(), score=1000, primary=True)

    for item in agent_candidates or []:
        sym = candidate_symbol(item)
        if not sym:
            continue
        extra: Dict[str, Any] = {}
        if isinstance(item, dict):
            if item.get("price") is not None:
                extra["price"] = item.get("price")
            if item.get("display_name"):
                extra["display_name"] = item.get("display_name")
            if item.get("price_increment") is not None:
                extra["price_increment"] = item.get("price_increment")
            if item.get("size_increment") is not None:
                extra["size_increment"] = item.get("size_increment")
        _push(sym, score=900, **extra)

    if "list_instruments" in caps:
        catalog = list_instruments(desk, exchange, account, query=requested)
        for ranked in rank_catalog_candidates(catalog, requested):
            _push(
                str(ranked.get("symbol") or "").strip(),
                score=ranked.get("score"),
                display_name=ranked.get("display_name"),
                price=ranked.get("price"),
            )

    if not merged and primary_native:
        _push(str(primary_native).strip(), score=1000, primary=True)

    return enrich_candidate_prices(
        desk, exchange, account, merged, limit=limit, capabilities=list(caps)
    )


def resolve_with_candidates(
    desk: Any,
    exchange: str,
    account: str,
    symbol: str,
    *,
    limit: int = INSTRUMENT_PICK_MAX,
) -> Dict[str, Any]:
    """One-shot resolve for WebTrade: unique | ambiguous (priced) | not found.

    Returns a plain dict consumable by WebTradeService /api/instruments/resolve.
    """
    requested = str(symbol or "").strip()
    try:
        caps = list(desk.capabilities(exchange) or [])
    except Exception:  # noqa: BLE001
        caps = []

    primary_native: Optional[str] = None
    agent_error_candidates: List[Any] = []
    resolve_error_code: Optional[str] = None
    resolve_error_message: Optional[str] = None
    instrument_payload: Optional[Dict[str, Any]] = None
    format_meta: Dict[str, Any] = {}

    if "resolve_instrument" in caps:
        try:
            response = desk.execute(
                {
                    "operation": "resolve_instrument",
                    "exchange": exchange,
                    "account": account,
                    "symbol": requested,
                }
            )
        except Exception as exc:  # noqa: BLE001
            resolve_error_code = "AGENT_EXCEPTION"
            resolve_error_message = str(exc)
            response = None
        if response is not None:
            if getattr(response, "success", False):
                inst = getattr(response, "instrument", None)
                if inst is not None:
                    if hasattr(inst, "to_dict"):
                        instrument_payload = inst.to_dict()
                    elif isinstance(inst, dict):
                        instrument_payload = dict(inst)
                    else:
                        instrument_payload = {
                            "symbol": str(getattr(inst, "symbol", "") or "").strip(),
                            "display_name": str(getattr(inst, "display_name", "") or "").strip(),
                            "requested_symbol": str(getattr(inst, "requested_symbol", "") or "").strip(),
                            "price_increment": getattr(inst, "price_increment", None),
                            "size_increment": getattr(inst, "size_increment", None),
                        }
                    primary_native = str((instrument_payload or {}).get("symbol") or "").strip() or None
                    if instrument_payload:
                        format_meta = {
                            k: instrument_payload.get(k)
                            for k in (
                                "price_increment",
                                "size_increment",
                                "price_decimals",
                                "size_decimals",
                            )
                            if instrument_payload.get(k) is not None
                        }
                if not primary_native:
                    resolve_error_code = "INSTRUMENT_NOT_FOUND"
                    resolve_error_message = "Instrument not found."
            else:
                err = getattr(response, "error", None)
                resolve_error_code = str(getattr(err, "code", "") or "INSTRUMENT_NOT_FOUND")
                resolve_error_message = str(
                    getattr(err, "message", "") or "Instrument not found."
                )
                data = getattr(response, "data", None)
                if isinstance(data, dict):
                    raw_cands = data.get("candidates")
                    if isinstance(raw_cands, list):
                        agent_error_candidates = list(raw_cands)

    # Unique success with no need to pick — same as Telegram continuing after Agree.
    if primary_native and resolve_error_code is None:
        # Still build candidates for optional confirm UI; WebTrade may open chart directly.
        candidates = build_priced_candidates(
            desk,
            exchange,
            account,
            requested,
            primary_native=primary_native,
            agent_candidates=agent_error_candidates,
            limit=limit,
            capabilities=caps,
        )
        return {
            "success": True,
            "status": "resolved",
            "query": requested,
            "requested_symbol": requested,
            "native_symbol": primary_native,
            "instrument": instrument_payload or {"symbol": primary_native},
            "display": f"{requested} → {primary_native}",
            "format_meta": format_meta,
            "candidates": candidates,
        }

    candidates = build_priced_candidates(
        desk,
        exchange,
        account,
        requested,
        primary_native=None,
        agent_candidates=agent_error_candidates,
        limit=limit,
        capabilities=caps,
    )

    if candidates:
        # Ambiguous or catalog-only hits — user must pick (never auto-guess).
        return {
            "success": False,
            "status": "ambiguous",
            "query": requested,
            "requested_symbol": requested,
            "native_symbol": None,
            "display": f"{requested} → multiple matches",
            "error": {
                "code": resolve_error_code or "INSTRUMENT_AMBIGUOUS",
                "message": resolve_error_message
                or f'Multiple instruments match "{requested}".',
            },
            "candidates": candidates,
        }

    return {
        "success": False,
        "status": "not_found",
        "query": requested,
        "requested_symbol": requested,
        "native_symbol": None,
        "display": f"{requested} → unresolved",
        "error": {
            "code": resolve_error_code or "INSTRUMENT_NOT_FOUND",
            "message": resolve_error_message or "Instrument not found.",
        },
        "candidates": [],
    }
