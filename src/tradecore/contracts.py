"""Frontend contract for the pilot's informational per-instrument ladder limit.

This is a venue metadata read, not permission to create that many orders.
The trusted product session supplies the current authorization predicate.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Scope:
    actor: str
    session: str
    desk: str
    venue: str
    account: str

    def __post_init__(self) -> None:
        for value in (self.actor, self.session, self.desk, self.venue, self.account):
            if type(value) is not str or not value.strip():
                raise ValueError('scope requires nonempty identity fields')


@dataclass(frozen=True, slots=True)
class TradingScope(Scope):
    """Trusted selection of exactly one native instrument, not a wildcard."""
    instrument: str

    def __post_init__(self) -> None:
        Scope.__post_init__(self)
        for value in (self.actor, self.session, self.desk, self.venue, self.account, self.instrument):
            if type(value) is not str or not value or value.strip() != value or not value.isprintable():
                raise ValueError('invalid trading identity')


class ScopeDenied(PermissionError):
    """Not the bound scope, or the product no longer grants access to it."""


class ReadUnavailable(RuntimeError):
    """The authoritative read failed or returned no usable limit."""


@dataclass(frozen=True, slots=True)
class Capabilities:
    """Port features, not remote health, venue limits or trading permissions."""

    reads: frozenset[str] = frozenset({'ladder_limit'})
    preview_binding: bool = False
    progress_scope: str = 'none'
    status_scope: str = 'none'
    resume_after_disconnect: bool = False
    durable_replay: bool = False


class LadderLimitPort(Protocol):
    def capabilities(self, scope: Scope) -> Capabilities: ...

    def read_ladder_limit(self, scope: Scope) -> int: ...


@dataclass(frozen=True, slots=True)
class BoundLimitReader:
    _bound: Scope
    _authorized: Callable[[Scope], bool]
    _read: Callable[[], int | None]

    def _check(self, scope: Scope) -> None:
        if type(scope) is not Scope or scope != self._bound or self._authorized(self._bound) is not True:
            raise ScopeDenied('scope not authorized')

    def capabilities(self, scope: Scope) -> Capabilities:
        self._check(scope)
        return Capabilities()

    def read_ladder_limit(self, scope: Scope) -> int:
        self._check(scope)
        try:
            limit = self._read()
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            raise ReadUnavailable('ladder limit unavailable') from None
        if type(limit) is not int or limit <= 0:
            raise ReadUnavailable('ladder limit unavailable')
        return limit
