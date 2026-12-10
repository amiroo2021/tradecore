"""Pure helpers for ranking and normalizing an already scoped instrument catalog."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Tuple

INSTRUMENT_LOOKUP_INFRASTRUCTURE_ERRORS = frozenset(
    {
        "AGENT_EXCEPTION",
        "ACCOUNT_MISMATCH",
        "INVALID_AGENT_RESPONSE",
        "UNKNOWN_EXCHANGE",
        "ACCOUNT_NOT_CONFIGURED",
    }
)


def is_instrument_lookup_unavailable(code: Any, data: Any = None) -> bool:
    """True when lookup did not complete and must not be reported as not-found."""
    if isinstance(data, dict):
        if data.get("lookup_performed") is False:
            return True
        if str(data.get("status") or "").strip().lower() == "unavailable":
            return True
    normalized = str(code or "").strip().upper()
    return normalized in INSTRUMENT_LOOKUP_INFRASTRUCTURE_ERRORS

_CONCEPT_GROUPS: Tuple[frozenset, ...] = (
    frozenset({"GOLD", "XAU", "XAUUSD", "XAUUSDT", "XAUUST"}),
    frozenset({"SILVER", "XAG", "XAGUSD", "XAGUSDT"}),
    frozenset({"OIL", "WTI", "BRENT", "CRUDE", "CL", "OILUSD", "CRUDEOIL"}),
    frozenset({"NATGAS", "NG", "GAS", "HENRY", "NATGASUSD"}),
    frozenset({"BTC", "BITCOIN", "XBT", "BTCUSD", "BTCUSDT"}),
    frozenset({"ETH", "ETHEREUM", "ETHER", "ETHUSD", "ETHUSDT"}),
    frozenset({"SOL", "SOLANA", "SOLUSD", "SOLUSDT"}),
)
_QUOTE_NOISE = frozenset({"USD", "USDT", "USDC", "PERP", "P", "USDTM", "USDCM"})


def candidate_symbol(item: Any) -> str:
    if isinstance(item, dict):
        return str(
            item.get("symbol")
            or item.get("native_symbol")
            or item.get("instrument")
            or item.get("market")
            or item.get("route_symbol")
            or ""
        ).strip()
    return str(item or "").strip()


def _tokenize_instrument(text: str) -> List[str]:
    raw = str(text or "").strip().upper()
    if not raw:
        return []
    parts = [p for p in re.split(r"[^A-Z0-9]+", raw) if p]
    out: List[str] = []
    for p in parts:
        if p in _QUOTE_NOISE:
            continue
        out.append(p)
        for suffix in ("USDT", "USDC", "USD", "PERP"):
            if p.endswith(suffix) and len(p) > len(suffix):
                base = p[: -len(suffix)]
                if base and base not in out:
                    out.append(base)
    return out


def symbol_search_hints(requested: str) -> List[str]:
    raw = str(requested or "").strip().upper()
    if not raw:
        return []
    hints: List[str] = [raw]
    hints.extend(_tokenize_instrument(raw))
    for suffix in ("USDT", "USDC", "USD", "PERP"):
        if raw.endswith(suffix) and len(raw) > len(suffix):
            prefix = raw[: -len(suffix)]
            if prefix and prefix not in hints:
                hints.append(prefix)
    expanded: List[str] = []
    for seed in list(hints):
        for group in _CONCEPT_GROUPS:
            if seed in group:
                for token in group:
                    if token not in hints and token not in expanded:
                        expanded.append(token)
    hints.extend(expanded)
    seen: set[str] = set()
    out: List[str] = []
    for h in hints:
        if h and h not in seen:
            seen.add(h)
            out.append(h)
    return out



def normalize_catalog(records: Any) -> List[Dict[str, Any]]:
    """Copy valid rows, preserving the agent's native identifier and increments."""
    if not isinstance(records, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in records:
        if not isinstance(item, dict):
            continue
        # Normalize symbol field for rankers (agents may only set native_symbol).
        sym = str(
            item.get("symbol")
            or item.get("native_symbol")
            or item.get("instrument")
            or item.get("market")
            or item.get("route_symbol")
            or item.get("display_symbol")
            or item.get("name")
            or ""
        ).strip()
        if not sym:
            continue
        row = dict(item)
        row["symbol"] = sym
        row.setdefault("native_symbol", sym)
        out.append(row)
    return out


def rank_catalog_candidates(catalog: List[Dict[str, Any]], requested: str) -> List[Dict[str, Any]]:
    if not catalog:
        return []
    req = str(requested or "").strip().upper()
    hints = symbol_search_hints(req)
    hint_set = {h.upper() for h in hints}

    def _local_rank() -> List[Dict[str, Any]]:
        scored: List[Tuple[int, float, str, Dict[str, Any]]] = []
        for raw in catalog:
            if not isinstance(raw, dict):
                continue
            sym = candidate_symbol(raw)
            if not sym:
                continue
            up = sym.upper()
            compact = up.replace(".", "").replace("-", "").replace("_", "").replace(" ", "")
            base = str(raw.get("base") or "").strip().upper()
            display = str(raw.get("display_name") or raw.get("displayName") or "").strip().upper()
            desc = str(
                raw.get("description") or raw.get("long_name") or raw.get("longName") or ""
            ).strip().upper()
            path = str(raw.get("path") or "").strip().upper()
            tokens = set(_tokenize_instrument(up))
            if base:
                tokens.update(_tokenize_instrument(base))
            if display:
                tokens.update(_tokenize_instrument(display))
            if desc:
                tokens.update(_tokenize_instrument(desc))

            score = 0
            # Priority: exact > prefix > token/concept > substring.
            if up == req or compact == req:
                score += 200
            elif up.startswith(req) or compact.startswith(req):
                score += 150
                # Bare base query (SOL) → prefer USD/USDT quotes over SOLJPY etc.
                rest = up[len(req):] if up.startswith(req) else compact[len(req):]
                if rest in {"USD", "USDT", "USDC", "UST"}:
                    score += 40
                elif rest in {"EUR", "GBP", "JPY", "AUD", "CAD", "CHF"}:
                    score += 5
            elif any(up.startswith(h) or compact.startswith(h) for h in hint_set if len(h) >= 3):
                score += 130
            if base and base == req:
                score += 80
            # Concept / token hits (SOL → SOLUSD via SOLANA group).
            if req in tokens or any(h in tokens for h in hint_set if len(h) >= 3):
                score += 100
            overlap = tokens & hint_set
            if overlap:
                score += 40
            blob = " ".join(x for x in (up, base, display, desc, path) if x)
            for h in sorted(hint_set, key=len, reverse=True):
                if len(h) >= 3 and h in blob:
                    # Prefer real crypto path matches over accidental substrings.
                    if h == req and up.startswith(h):
                        score += 50
                    elif h == req:
                        score += 30
                    else:
                        score += 15
                    break
            # Penalize very short symbols that only fuzzy-match a longer query (SO vs SOL).
            if len(up) < len(req) and not req.startswith(up):
                score -= 40
            if len(up) <= 2 and len(req) >= 3:
                score -= 30
            # Accidental substring: USOUSD contains neither SOL as prefix — mild score only via fuzzy.
            best_ratio = 0.0
            for cand_txt in (up, base, display, *tokens):
                if not cand_txt:
                    continue
                r = SequenceMatcher(None, req, cand_txt).ratio()
                if r > best_ratio:
                    best_ratio = r
                for h in hint_set:
                    if h == req:
                        continue
                    r2 = SequenceMatcher(None, h, cand_txt).ratio()
                    if r2 > best_ratio:
                        best_ratio = r2
            if best_ratio >= 0.9:
                score += 40
            elif best_ratio >= 0.75:
                score += 25
            elif best_ratio >= 0.55:
                score += 10
            elif best_ratio >= 0.4:
                score += 3

            if score <= 0:
                continue
            entry = {
                "symbol": sym,
                "display_name": str(raw.get("display_name") or raw.get("displayName") or "").strip(),
                "score": score,
                "fuzzy": round(best_ratio, 3),
            }
            if raw.get("price") is not None:
                entry["price"] = str(raw.get("price"))
            scored.append((score, best_ratio, up, entry))

        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        if not scored:
            return []
        best = scored[0][0]
        # Keep strong matches; always retain exact/prefix tier if present.
        floor = max(80, int(best * 0.5)) if best >= 100 else (40 if best >= 40 else max(15, int(best * 0.5)))
        keep = [t for t in scored if t[0] >= floor]
        if not keep:
            keep = scored[: min(3, len(scored))]
        return [t[3] for t in keep]

    # Prefer local exact/prefix ranking for short ticker queries.
    local = _local_rank()
    if local:
        top = int(local[0].get("score") or 0)
        if top >= 100 or any(
            str(e.get("symbol") or "").upper().startswith(req) for e in local if req
        ):
            return local

    return local
