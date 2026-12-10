"""Reya's secondary credential lookup is bound explicitly by the product shim."""
from pathlib import Path
from threading import Lock

from ._legacy import bind_legacy_module

_lock = Lock()


def unbound_secondary_env():
    raise RuntimeError('No product credential path is bound')


def bind_reya_module(name, implementation, *, fixed_secondary_env):
    # None selects dynamic HOME; preserve a product's explicit fixed path verbatim.
    with _lock:
        policy = (fixed_secondary_env,)
        prior = vars(implementation).get('_product_env_policy')
        if prior is not None and prior != policy:
            raise RuntimeError('Reya already bound to a different product credential path')
        if prior is None:
            implementation._secondary_env = (lambda: Path.home() / '.hermes/.env') if fixed_secondary_env is None else (lambda: Path(fixed_secondary_env))
            implementation._product_env_policy = policy
        bind_legacy_module(name, implementation)
