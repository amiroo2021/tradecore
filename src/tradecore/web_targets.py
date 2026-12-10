"""Strict browser management selectors for bound-preview workflows."""
def valid_target_id(value):
    return type(value) in (str, int) and str(value).strip() != ""


def valid_target_ids(value):
    return isinstance(value, list) and bool(value) and all(valid_target_id(v) for v in value)


def valid_cancel_body(body, *, exact):
    allowed = {"exchange", "account", "symbol", "side", "type", "order_type", "display_type", "classification", "order_ids"}
    # Never discard an unrecognized selector and fall back to a group cancel.
    return (isinstance(body, dict) and not body.keys() - allowed and
            (valid_target_ids(body.get("order_ids")) if exact or "order_ids" in body else True))
