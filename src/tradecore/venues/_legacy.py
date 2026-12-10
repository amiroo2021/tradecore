"""Keep one implementation when a file-based loader retains the pre-alias shim."""
import sys
from types import ModuleType


class _RetainedShim(ModuleType):
    # Preserve the shim's import metadata, but never store a second set of
    # venue globals. Patches from either side must reach the executing code.
    def __getattr__(self, key):
        return getattr(self._venue_target, key)

    def __setattr__(self, key, value):
        if key.startswith('__'):
            return super().__setattr__(key, value)
        setattr(self._venue_target, key, value)

    def __delattr__(self, key):
        if key.startswith('__'):
            return super().__delattr__(key)
        delattr(self._venue_target, key)


def bind_legacy_module(name: str, target: ModuleType) -> None:
    shim = sys.modules[name]
    if shim is not target:
        shim.__dict__['_venue_target'] = target
        shim.__class__ = _RetainedShim
        sys.modules[name] = target
