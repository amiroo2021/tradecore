"""Serving receivers retain one authority for their entire process generation."""

from types import ModuleType


class BoundReceiver:
    @classmethod
    def bind_default_desk(cls, factory):
        """A concrete frontend has one product-provided default, never a fallback."""
        previous = vars(cls).get("_default_provider")
        if previous is not None and previous.__func__ is not factory:
            raise RuntimeError("Telegram authority already configured; restart required")
        cls._default_provider = staticmethod(factory)

    def _new_desk(self):
        provider = type(self).__dict__.get("_default_provider")
        if provider is None:
            raise RuntimeError("Telegram authority not configured")
        return provider.__func__()

    def seal_for_serving(self):
        class_fields = {name for cls in type(self).__mro__ for name in vars(cls)}
        if vars(self).keys() & class_fields:
            raise RuntimeError("shadowed Telegram receiver")
        object.__setattr__(self, "_serving_sealed", True)

    def __setattr__(self, name, value):
        if vars(self).get("_serving_sealed") and (name == "_serving_sealed" or
                any(name in vars(cls) for cls in type(self).__mro__)):
            raise AttributeError("Telegram dispatch sealed; restart required")
        if name == "_desk" and name in vars(self):
            raise AttributeError("Telegram authority already bound; restart required")
        super().__setattr__(name, value)

    def __delattr__(self, name):
        if name in ("_desk", "_serving_sealed"):
            raise AttributeError("Telegram authority already bound; restart required")
        super().__delattr__(name)


class ServingExports(ModuleType):
    """Prevent an ordinary hot swap of dispatch exports after publication."""

    def __setattr__(self, name, value):
        if name in self.__dict__.get("_sealed_exports", ()):
            raise AttributeError("Telegram registration sealed; restart required")
        super().__setattr__(name, value)

    def __delattr__(self, name):
        if name in self.__dict__.get("_sealed_exports", ()):
            raise AttributeError("Telegram registration sealed; restart required")
        super().__delattr__(name)


def publish(module, receiver_type, get_receiver):
    """Atomically publish adapter imports, not a mirror of a dispatcher."""
    namespace = vars(module)
    with module._registration_lock:
        if module._sealed_exports:
            raise RuntimeError("Telegram frontend already registered; restart required")
        receiver = get_receiver()
        if type(receiver) is not receiver_type:
            raise RuntimeError("wrong Telegram authority")
        methods = {module._PREFIX + slot: getattr(receiver, module._PREFIX + slot) for slot in module._SLOTS}
        if methods.keys() & namespace.keys():
            raise RuntimeError("ambiguous pre-existing Telegram dispatch export")
        receiver.seal_for_serving()
        methods["_sealed_exports"] = frozenset((*methods, "_sealed_exports", "__class__"))
        namespace.update(methods)
