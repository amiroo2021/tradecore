"""A narrow port for an already authenticated product session; not a signer.

The product supplies a trusted, current ``grant(scope, action)`` (not HTTP input).
Actions are bind/capabilities/preview/confirm/status/progress and individual native
operation names. Retain the instance per session/draft; only its latest preview
can be confirmed, once, within five minutes. Display the sealed scope and payload
and attach that preview to the user's confirmation; never rebuild it on submit.
A new UniTrade instance may observe an existing preview, not execute it. Classic
receipts are bounded presentation data belonging to one instance only.
"""
from collections.abc import Callable
from dataclasses import astuple, dataclass
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
import re
from secrets import token_hex
from threading import RLock
from time import monotonic
from typing import Protocol

from .contracts import ReadUnavailable, ScopeDenied, TradingScope


@dataclass(frozen=True, slots=True)
class LimitOrder:
    side: str
    price: str
    volume: str


@dataclass(frozen=True, slots=True)
class CancelEntries:
    side: str
    order_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Protection:
    operation: str   # set_tp or set_sl for the selected position
    price: str


@dataclass(frozen=True, slots=True)
class Ladder:
    side: str
    start_price: str
    end_price: str
    total_volume: str
    children: tuple[tuple[str, str], ...]  # exact (price, size), in display order


Intent = LimitOrder | CancelEntries | Protection | Ladder
Grant = Callable[[TradingScope, str], bool]


def _amount(value):
    if (type(value) is not str or len(value) > 64 or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value)
            or not any(c in '123456789' for c in value)):
        raise ValueError('positive fixed-point decimal string required')
    return value


def request_fields(scope: TradingScope, intent: Intent) -> dict:
    """Closed wire vocabulary. No routing, confirmation or agent options from a caller."""
    body = dict(exchange=scope.venue, account=scope.account, symbol=scope.instrument)
    if type(intent) is Protection:
        if type(intent.operation) is not str or intent.operation not in ('set_tp', 'set_sl'):
            raise ValueError('unknown protection')
        return dict(body, operation=intent.operation, price=_amount(intent.price))
    if not isinstance(intent, (LimitOrder, CancelEntries, Ladder)) or type(intent) not in (LimitOrder, CancelEntries, Ladder):
        raise ValueError('unknown intent')
    if type(intent.side) is not str or intent.side not in ('buy', 'sell'):
        raise ValueError('unknown side')
    body['side'] = intent.side
    if type(intent) is LimitOrder:
        return dict(body, operation='new_order', order_type='limit', price=_amount(intent.price), volume=_amount(intent.volume))
    if type(intent) is CancelEntries:
        ids = intent.order_ids
        if (type(ids) is not tuple or not 1 <= len(ids) <= 1000 or
                any(type(i) is not int or not 0 < i < 2**64 for i in ids) or len(ids) != len(set(ids))):
            raise ValueError('distinct positive venue order IDs required')
        return dict(body, operation='cancel_order_group', classification='entry_limit', order_ids=list(ids))
    if type(intent) is not Ladder:
        raise ValueError('unknown ladder')
    if type(intent.children) is not tuple or not 2 <= len(intent.children) <= 1000:
        raise ValueError('exact ladder children required')
    children = []
    for row in intent.children:
        if type(row) is not tuple or len(row) != 2:
            raise ValueError('expected price and size')
        children.append(dict(price=_amount(row[0]), size=_amount(row[1])))
    prices = [Fraction(row['price']) for row in children]
    bounds = Fraction(_amount(intent.start_price)), Fraction(_amount(intent.end_price))
    if ((prices[0], prices[-1]) != bounds or any(
            not (a > b if intent.side == 'buy' else a < b) for a, b in zip(prices, prices[1:]))
            or sum(Fraction(row['size']) for row in children) != Fraction(_amount(intent.total_volume))):
        raise ValueError('ladder children disagree with displayed bounds or volume')
    return dict(body, operation='ladder', distribution='uniform', start_price=intent.start_price,
                end_price=_amount(intent.end_price), total_volume=_amount(intent.total_volume),
                order_count=len(children), preview_children=children)


@dataclass(frozen=True, slots=True)
class Preview:
    scope: TradingScope
    nonce: str
    payload: str  # exactly the displayed economic request, immutable JSON

    @property
    def operation_id(self) -> str:
        # Actor and session are bound without putting either in the venue request.
        seal = json.dumps(['tradecore/1', astuple(self.scope), self.nonce, self.payload], separators=(',', ':'))
        return sha256(seal.encode()).hexdigest()

    def request(self) -> dict:
        return dict(json.loads(self.payload), desk=self.scope.desk, operation_id=self.operation_id,
                    selection_mode='exact_native_port')


@dataclass(frozen=True, slots=True)
class Receipt:
    operation_id: str
    state: str
    reported: int | None = None  # accepted children / acknowledged cancels, not inferred fills
    requested: int | None = None
    verified: bool | None = None


def scoped_receipt(preview: Preview, state: str, result: dict | None = None) -> Receipt:
    """Project the authority's receipt. Never invent evidence from a success flag."""
    return request_receipt(preview.operation_id, preview.request(), state, result)


def request_receipt(ident, req, state, result):
    """Use the same native evidence checks at backend settlement and presentation."""
    terminal = state in ('reported', 'complete', 'partial')
    if result is None and terminal:
        return Receipt(ident, 'ambiguous')
    if result is None:
        return Receipt(ident, state)
    if type(result) is not dict or any(result.get(k) != req[k] for k in ('operation','exchange','account')):
        return Receipt(ident, 'ambiguous')
    key = {'new_order':'order', 'cancel_order_group':'cancel_group', 'set_tp':'position_action',
           'set_sl':'position_action', 'ladder':'ladder'}[req['operation']]
    component = result.get(key)
    if component is None:
        return Receipt(ident, 'ambiguous' if terminal else state)
    if (type(component) is not dict or component.get('symbol') != req['symbol']
            or ('side' in req and component.get('side') != req['side'])):
        return Receipt(ident, 'ambiguous')
    verified = component.get('verified')
    if verified is not None and type(verified) is not bool:
        return Receipt(ident, 'ambiguous')
    reported = requested = None
    if key in ('ladder', 'cancel_group'):
        reported = component.get('accepted_child_count' if key == 'ladder' else 'cancelled_order_count')
        requested = component.get('requested_order_count' if key == 'ladder' else 'targeted_order_count')
        if any(n is not None and (type(n) is not int or n < 0) for n in (reported,requested)):
            return Receipt(ident, 'ambiguous')
        if reported is not None and requested is not None and reported > requested:
            return Receipt(ident, 'ambiguous')
    if terminal:
        def oid(value):
            return type(value) is int and 0 < value < 2**64
        def equal(value, expected):
            try:
                return Decimal(_amount(value)) == Decimal(_amount(expected))
            except ValueError:
                return False
        valid = verified is True
        if key == 'order':
            valid = (valid and oid(component.get('exchange_order_id')) and component.get('order_type') == 'limit'
                     and equal(component.get('submitted_price'), req['price'])
                     and equal(component.get('submitted_volume'), req['volume']))
        elif key == 'position_action':
            valid = (valid and component.get('operation') == req['operation'] and component.get('removed') is False
                     and oid(component.get('exchange_order_id')) and equal(component.get('price'), req['price']))
        elif key == 'ladder':
            ids = component.get('child_order_ids') or []
            valid = (valid and requested == req['order_count'] and type(ids) is list and all(oid(i) for i in ids)
                     and reported == len(set(ids)) == len(ids) and (state == 'partial' or reported == requested))
        else:
            absent = component.get('confirmed_absent_count')
            remaining = component.get('remaining_target_count')
            valid = (valid and requested == len(req['order_ids']) and reported is not None
                     and type(absent) is int and type(remaining) is int and min(absent, remaining) >= 0
                     and absent + remaining == requested and (state == 'partial' or remaining == 0))
        if not valid:
            return Receipt(ident, 'ambiguous')
    return Receipt(ident, state, reported, requested, None if state == 'ambiguous' and verified else verified)


@dataclass(frozen=True, slots=True)
class TradingFeatures:
    reads: frozenset[str]
    writes: frozenset[str]
    progress_scope: str
    status_scope: str
    resume_after_disconnect: bool  # read-only receipt recovery, never submit
    durable_replay: bool          # backend admission/dedup only
    preview_binding: bool = True


class TradingPort(Protocol):
    def capabilities(self, scope: TradingScope) -> TradingFeatures: ...
    def read_balance(self, scope: TradingScope) -> dict: ...
    def read_book(self, scope: TradingScope) -> dict: ...
    def read_market_price(self, scope: TradingScope) -> str: ...
    def read_instrument(self, scope: TradingScope) -> dict: ...
    def preview(self, scope: TradingScope, intent: Intent) -> Preview: ...
    def confirm(self, scope: TradingScope, preview: Preview) -> Receipt: ...
    def status(self, scope: TradingScope, preview: Preview) -> Receipt: ...
    def progress(self, scope: TradingScope, preview: Preview) -> tuple[dict, ...]: ...


_READS = frozenset({'balance', 'positions_orders', 'market_price', 'resolve_instrument'})
_WRITES = frozenset({'new_order', 'cancel_order_group', 'ladder', 'set_tp', 'set_sl'})


def check_binding(scope: TradingScope, grant: Grant) -> None:
    if (type(scope) is not TradingScope or (scope.desk, scope.venue) != ('perp', 'hyperliquid')
            or grant(scope, 'bind') is not True):
        raise ScopeDenied('not authorized for this trading port')


class SessionPort:
    """Shared presentation lifecycle only. Product subclasses own all authority calls."""
    _remote = False

    def __init__(self, scope: TradingScope, grant: Grant, authority):
        self._scope, self._grant, self._authority = scope, grant, authority
        self._lock = RLock()
        self._current = None
        self._deadline = 0.0

    def _check(self, scope, op):
        if (type(scope) is not TradingScope or scope != self._scope or self._grant(self._scope, 'bind') is not True
                or self._grant(self._scope, op) is not True):
            raise ScopeDenied('scope or action not authorized')

    def _available(self, scope):
        try:
            caps = self._authority.capabilities(scope.venue)
            if type(caps) is not list or any(type(op) is not str for op in caps):
                raise ValueError
            return set(caps)
        except Exception:
            raise ReadUnavailable('capabilities unavailable') from None

    def capabilities(self, scope):
        self._check(scope, 'capabilities')
        ops = self._available(scope) & (_READS | _WRITES)
        ops = {op for op in ops if self._grant(scope, op) is True}
        if 'resolve_instrument' not in ops or not all(
                self._grant(scope, action) is True for action in ('preview','confirm','status')):
            ops -= _WRITES
        locality = 'backend-operation' if self._remote else 'bound-instance'
        return TradingFeatures(frozenset(ops & _READS), frozenset(ops & _WRITES), locality, locality,
                               self._remote, self._remote)

    def _read(self, scope, operation):
        self._check(scope, operation)
        if operation not in _READS or operation not in self._available(scope):
            raise ReadUnavailable('unsupported read')
        self._check(scope, operation)
        try:
            result = self._authority.execute(dict(operation=operation, exchange=scope.venue,
                                                  account=scope.account, symbol=scope.instrument))
            if (result.success is not True or (result.operation, result.exchange, result.account) !=
                    (operation, scope.venue, scope.account)):
                raise ValueError
            if operation == 'balance':
                item = result.balance
                if (type(item.unit) is not str or not item.unit.strip() or type(item.value) is not str
                        or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?', item.value)):
                    raise ValueError
                value = {'value': item.value, 'unit': item.unit}
            elif operation == 'positions_orders':
                if (result.data or {}).get('partial_coverage'):
                    raise ValueError
                value = {}
                for key in ('positions', 'order_groups'):
                    rows = getattr(result, key)
                    if type(rows) is not list:
                        raise ValueError
                    projected = []
                    for row in rows:
                        # Hyperliquid uses route coin when the native ID is absent.
                        native = row.exchange_instrument if row.exchange_instrument is not None else row.symbol
                        if type(native) is not str or not native:
                            raise ValueError
                        if native == scope.instrument:
                            projected.append(row.to_dict())
                    value[key] = projected
            elif operation == 'resolve_instrument':
                item = result.instrument
                if item.requested_symbol != scope.instrument or item.symbol != scope.instrument:
                    raise ValueError
                value = item.to_dict()
            else:
                item = result.market_price
                if item.requested_symbol != scope.instrument or item.market != scope.instrument:
                    raise ValueError
                value = _amount(item.mark_price)
        except Exception:
            raise ReadUnavailable('instrument read unavailable') from None
        self._check(scope, operation)
        return value

    def read_balance(self, scope):
        return self._read(scope, 'balance')

    def read_book(self, scope):
        return self._read(scope, 'positions_orders')

    def read_market_price(self, scope):
        return self._read(scope, 'market_price')

    def read_instrument(self, scope):
        return self._read(scope, 'resolve_instrument')

    def preview(self, scope, intent):
        self._check(scope, 'preview')
        fields = request_fields(scope, intent)
        op = fields['operation']
        self._check(scope, op)
        with self._lock:
            self._current = None
            self._require_supported(scope, fields)
            p = Preview(scope, token_hex(16), json.dumps(fields, sort_keys=True, separators=(',', ':')))
            self._register(p)
            self._current, self._deadline = p, monotonic() + 300
            return p

    def _require_supported(self, scope, fields):
        op = fields['operation']
        if op not in self._available(scope):
            raise ValueError('operation not supported by this authority')
        instrument = self.read_instrument(scope)  # exact native route, never an ambiguous alias
        if op in ('new_order','set_tp','set_sl'):
            # Refuse, rather than silently altering displayed economics. Use the
            # actual authority's price normalizer; venue execution still owns its
            # final validation and current-position sizing for TP/SL.
            step = Decimal(_amount(instrument.get('size_increment')))
            normalized = step.normalize().as_tuple()
            if normalized.digits != (1,) or not isinstance(normalized.exponent, int) or normalized.exponent > 0:
                raise ValueError('unsupported size precision')
            price = Decimal(fields['price'])
            if (self._preview_price(scope, price, -normalized.exponent) != price
                    or Decimal(str(float(price))) != price):
                raise ValueError('price would change at submission')
            if op == 'new_order':
                volume = Decimal(fields['volume'])
                if Fraction(volume) % Fraction(step) or Decimal(str(float(volume))) != volume:
                    raise ValueError('volume would change at submission')
        self._check(scope, op)

    def _preview_price(self, scope, price, size_decimals):
        raise NotImplementedError

    def _check_preview(self, scope, p, action):
        self._check(scope, action)
        if type(p) is not Preview or type(p.scope) is not TradingScope or p.scope != self._scope:
            raise ScopeDenied('preview scope mismatch')
        if type(p.payload) is not str or type(p.nonce) is not str or not re.fullmatch('[0-9a-f]{32}', p.nonce):
            raise ValueError('invalid preview')
        op = p.request()['operation']
        if type(op) is not str or op not in _WRITES:
            raise ValueError('invalid preview operation')
        self._check(scope, op)
        return op

    def confirm(self, scope, preview):
        with self._lock:
            op = self._check_preview(scope, preview, 'confirm')
            if preview != self._current or monotonic() >= self._deadline:
                raise ValueError('preview stale, changed or already claimed')
            try:
                self._require_supported(scope, preview.request())
            except (ValueError, ReadUnavailable):
                self._current = None
                raise
            if monotonic() >= self._deadline:
                raise ValueError('preview expired')
            self._check(scope, 'confirm')
            self._check(scope, 'status')
            self._current = None  # claim BEFORE crossing the authority boundary; never retry
        result = self._submit(preview)
        self._check_preview(scope, preview, 'status')
        return result

    def _register(self, preview):
        raise NotImplementedError

    def _submit(self, preview):
        raise NotImplementedError
