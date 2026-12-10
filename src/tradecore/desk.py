"""Pure desk transformations. Agent loading, access, gates and invocation are product-owned."""
from __future__ import annotations

from typing import Any, List

from .canonical import CanonicalResponse, make_failure


def normalize_accounts(accounts: Any) -> list:
    if not isinstance(accounts, list):
        return []

    normalized: List[Any] = []
    seen_strings: set[str] = set()
    seen_structured: set[tuple[str, str]] = set()
    for entry in accounts:
        if isinstance(entry, str):
            alias = entry.strip()
            if not alias or alias in seen_strings:
                continue
            seen_strings.add(alias)
            normalized.append(alias)
            continue
        if isinstance(entry, dict):
            alias = str(entry.get("account", "")).strip()
            if not alias:
                continue
            label = str(entry.get("label", alias)).strip() or alias
            chain = str(entry.get("chain", "")).strip()
            key = (alias, chain)
            if key in seen_structured:
                continue
            seen_structured.add(key)
            item = {"account": alias, "label": label}
            if chain:
                item["chain"] = chain
            normalized.append(item)

    def _sort_key(item: Any) -> tuple[str, str]:
        if isinstance(item, str):
            return (item.lower(), item.lower())
        if isinstance(item, dict):
            return (
                str(item.get("account", "")).lower(),
                str(item.get("chain", "")).lower(),
            )
        return ("", "")

    return sorted(normalized, key=_sort_key)


def normalize_capabilities(caps: Any) -> list[str]:
    if not isinstance(caps, list):
        return []
    return [c for c in caps if isinstance(c, str)]


def request_error(operation: Any, exchange: Any, account: Any) -> CanonicalResponse | None:
    """Preserve the legacy missing-field precedence. This is not an admission check."""
    if not operation:
        return make_failure("", exchange or "", account or "", "INVALID_REQUEST", "Missing 'operation' in request.")
    if not exchange:
        return make_failure(operation, "", account or "", "MISSING_EXCHANGE", "Missing 'exchange' in request.")
    if not account:
        return make_failure(operation, exchange, "", "MISSING_ACCOUNT", "Missing 'account' in request.")
    return None


def agent_contract_error(module: Any, expected_exchange: str | None, *, spot: bool) -> str | None:
    """Validate a product-loaded module without discovering or importing a venue."""
    if module is None:
        return "module is None"
    for attr in ("name", "list_accounts", "capabilities", "execute"):
        if not hasattr(module, attr):
            return f"missing required attribute {attr!r}"
        if spot and attr != "name" and not callable(getattr(module, attr)):
            return f"required attribute {attr!r} must be callable"
    name = module.name
    if not isinstance(name, str) or not name.strip():
        return "name must be a non-empty string"
    if expected_exchange and name.strip() != expected_exchange:
        source = "spot filename" if spot else "filename"
        return f"name {name!r} does not match {source} exchange {expected_exchange!r}"
    return None


def response_mismatches(request: dict, response: Any, *, spot: bool) -> list[str]:
    """Inspect a result, retaining the product desks' distinct legacy contracts."""
    if not isinstance(response, CanonicalResponse):
        return ["response_type"]
    if not spot:
        return []
    return [field for field in ("operation", "exchange", "account")
            if getattr(response, field, None) != request.get(field)]
