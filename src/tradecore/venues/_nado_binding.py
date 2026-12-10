"""Nado's mutable limiter and wire user-agent belong to the current product process."""
from threading import Lock

from ._candle_port import bind_candle_module

_lock = Lock()


def bind_nado_module(name, implementation, read, supported, rate_module, user_agent):
    with _lock:
        bound = vars(implementation).get('_product_rate_binding')
        if bound is not None and (bound[0] is not rate_module or bound[1] != user_agent):
            raise RuntimeError('Nado already bound to a different product rate policy')
        if bound is None:
            # Never construct a second limiter in the wheel. Its scope, including
            # retry-after state and in-flight reservations, is product-owned.
            implementation.nado_rate_limit = rate_module
            implementation._USER_AGENT = user_agent
            implementation._product_rate_binding = (rate_module, user_agent)
        bind_candle_module(name, implementation, read, supported)
