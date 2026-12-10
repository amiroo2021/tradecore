"""Unsigned Hyperliquid ladder checks; the product owns SDK/transport and journals."""
from decimal import Decimal, InvalidOperation


def _positive(value):
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError("Expected a positive finite price or quantity.")
    return number


def perp_children_match(shown, rows, *, symbol, is_buy, reduce_only):
    """Compare the complete display against actual float-converted SDK inputs."""
    if not isinstance(shown, list) or not shown or len(shown) != len(rows):
        return False
    try:
        return all(isinstance(child, dict) and set(child) == {"price", "size"}
                   and row["coin"] == symbol and row["is_buy"] is is_buy
                   and row["reduce_only"] is reduce_only
                   and row["order_type"] == {"limit": {"tif": "Gtc"}}
                   and _positive(child["price"]) == _positive(row["limit_px"])
                   and _positive(child["size"]) == _positive(row["sz"])
                   for child, row in zip(shown, rows))
    except (KeyError, InvalidOperation, ValueError, TypeError):
        return False


def _wire_text(value):
    text = format(_positive(value), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def checked_spot_action_bytes(batches, asset_id, *, build, pack):
    """Check every unsigned action and return only immutable, already-checked bytes.

    The SDK adapter supplies unsigned serialization. Key order and numeric types
    matter: compare encodings, not Python dictionaries (True == 1 in Python).
    """
    actions = []
    for index, batch in enumerate(batches, 1):
        expected = [dict(a=asset_id, b=c["side"].upper() == "BUY",
                         p=_wire_text(c["price"]), s=_wire_text(c["quantity"]),
                         r=False, t={"limit": {"tif": "Gtc"}}, c=c["client_order_id"]) for c in batch]
        expected_bytes = pack({"type": "order", "orders": expected, "grouping": "na"})
        actual = bytes(pack(build(batch)))
        if actual != expected_bytes:
            raise ValueError(f"Batch {index}: serialized SDK action differs from preview.")
        actions.append(actual)
    return actions
