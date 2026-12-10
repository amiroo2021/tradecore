"""Explicit product read adapter for agents whose OHLCV provider lives with the product.

There is no service discovery, fallback provider or execution route here. Product
processes are isolated; a wheel loaded without its product only lacks candle reads.
"""
from threading import Lock

from ._legacy import bind_legacy_module

_lock = Lock()


def has_native_candles(exchange):
    return False


def handle_candles_operation(exchange, account, request):
    from ..canonical import make_failure
    return make_failure(operation='candles', exchange=exchange, account=account,
                        code='CANDLES_UNAVAILABLE', message='No product candle reader is bound.')


def bind_candle_module(name, implementation, read, supported):
    """Bind only OHLCV handlers, exactly once for this loaded venue implementation."""
    if not callable(read) or not callable(supported):
        raise TypeError('Expected candle read and capability functions')
    with _lock:
        bound = vars(implementation).get('_product_candle_binding')
        if bound is None:
            implementation.handle_candles_operation = read
            implementation.has_native_candles = supported
            implementation._product_candle_binding = (read, supported)
        elif bound[0] is not read or bound[1] is not supported:
            raise RuntimeError('Venue already bound to a different product candle reader')
        bind_legacy_module(name, implementation)
