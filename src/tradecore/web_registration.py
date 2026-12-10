"""Register and resolve concrete FastAPI routes and their immutable response resources."""
from dataclasses import asdict, dataclass
from hashlib import sha256
from inspect import getclosurevars
from types import CodeType, MappingProxyType, MethodType
from typing import NamedTuple

from fastapi import Depends, HTTPException, Request, Response
from email.utils import formatdate
from secrets import token_hex
from starlette.responses import FileResponse, MalformedRangeHeader, RangeNotSatisfiable, PlainTextResponse
from starlette.staticfiles import StaticFiles, NotModifiedResponse
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute, get_request_handler, request_response
from starlette.routing import Route as StarletteRoute

from .browser_resources import BROWSER_MANIFEST, CheckedResource, load_browser_resources


@dataclass(frozen=True)
class WebCapabilities:
    bound_management: bool
    cross_frontend_status: bool
    durable_replay: bool

    def as_dict(self):
        return asdict(self)


class Route(NamedTuple):
    verb: str
    path: str
    method: str
    slot: str
    guard: str | None = None
    capability: str | None = None


def surface_resources(surface):
    prefix = surface + '/'
    return MappingProxyType({k.removeprefix(prefix): v for k, v in load_browser_resources().items() if k.startswith(prefix)})


class BrowserEndpoints:
    def __init__(self, desk, assets):
        self._desk = desk
        self.assets = assets

    def static(self, asset: str, request: Request) -> Response:
        resource = self.assets.get(asset)
        if resource is None:
            raise HTTPException(status_code=404)
        # Validators and byte ranges refer to the immutable, already verified body.
        # Never delegate delivery to FileResponse: it would reopen the path.
        body = resource.body
        headers = {'ETag': '"' + sha256(body).hexdigest() + '"',
                   'Last-Modified': formatdate(resource.modified_at, usegmt=True), 'Accept-Ranges': 'bytes'}
        resp = Response(body, media_type=resource.media_type, headers=headers)
        if (request.headers.get('if-none-match') == '*' or
                StaticFiles().is_not_modified(resp.headers, request.headers)):
            return NotModifiedResponse(resp.headers)
        raw_range = request.headers.get('range')
        if not raw_range or request.headers.get('if-range') not in (None, headers['ETag'], headers['Last-Modified']):
            return resp
        try:
            ranges = FileResponse._parse_range_header(raw_range, len(body))
        except MalformedRangeHeader as exc:
            return PlainTextResponse(exc.content, status_code=400)
        except RangeNotSatisfiable:
            return Response(status_code=416, headers={'Content-Range': f'bytes */{len(body)}'})
        if len(ranges) == 1:
            start, end = ranges[0]
            headers['Content-Range'] = f'bytes {start}-{end-1}/{len(body)}'
            return Response(body[start:end], status_code=206, media_type=resource.media_type, headers=headers)
        boundary = token_hex(13)
        parts = []
        for start, end in ranges:
            parts.extend((f'--{boundary}\r\nContent-Type: {resp.headers["content-type"]}\r\n'
                          f'Content-Range: bytes {start}-{end-1}/{len(body)}\r\n\r\n'.encode('ascii'),
                          body[start:end], b'\r\n'))
        parts.append(f'--{boundary}--'.encode('ascii'))
        return Response(b''.join(parts), status_code=206, headers=headers,
                        media_type='multipart/byteranges; boundary=' + boundary)

    def receipt_script(self, request: Request) -> Response:
        return self.static('operation-receipts.js', request)


BROWSER = (Route('GET', '/static/{asset:path}', 'static', 'static'),
           Route('HEAD', '/static/{asset:path}', 'static', 'static_head'),
           Route('GET', '/operation-receipts.js', 'receipt_script', 'receipt_script', capability='cross_frontend_status'))


def _definition(surface):
    if surface == 'webtrade':
        from .webtrade_routes import ROUTES, WebTradeRoutes
        return ROUTES, WebTradeRoutes
    if surface == 'webtrade2':
        from .webtrade2_routes import ROUTES, WebTrade2Routes
        return ROUTES, WebTrade2Routes
    raise ValueError('unknown web surface')


def install_routes(app, surface, endpoints):
    routes, cls = _definition(surface)
    if type(endpoints) is not cls or getattr(endpoints, 'p2', endpoints.svc).desk is not endpoints._desk:
        raise RuntimeError('different service adapters')
    browser = BrowserEndpoints(endpoints._desk, endpoints.assets)
    for item in routes + BROWSER:
        if item.capability and not getattr(endpoints.capabilities, item.capability):
            continue
        target = browser if item in BROWSER else endpoints
        dependencies = [Depends(getattr(target, item.guard))] if item.guard else []
        app.add_api_route(item.path, getattr(target, item.method), methods=[item.verb], dependencies=dependencies)


def _inner_code(factory):
    code, = (c for c in factory.__code__.co_consts if isinstance(c, CodeType) and c.co_name == 'app')
    return code


def _serving_dependant(route):
    # FastAPI wraps an APIRoute twice. Follow the wrappers used by the ASGI
    # router, not just its public metadata. Refuse unknown framework shapes.
    if getattr(route.app, '__code__', None) is not _inner_code(request_response):
        raise RuntimeError('unexpected ASGI route wrapper')
    f = getclosurevars(route.app).nonlocals.get('f')
    if getattr(f, '__code__', None) is not _inner_code(get_request_handler):
        raise RuntimeError('unexpected FastAPI route handler')
    dep = getclosurevars(f).nonlocals.get('dependant')
    if dep is not route.dependant or dep.call is not route.endpoint:
        raise RuntimeError('substituted FastAPI endpoint')
    return dep


def _bound(call, cls, name):
    if type(call) is not MethodType or type(call.__self__) is not cls or call.__func__ is not vars(cls)[name]:
        raise RuntimeError('wrong bound wheel endpoint: ' + name)
    if vars(call.__self__).keys() & vars(cls).keys():
        raise RuntimeError('shadowed wheel method')
    return call.__self__


def _unshadowed(instance, expected):
    if type(instance) is not expected or any(
        callable(getattr(expected, name, None)) for name in vars(instance)
    ):
        raise RuntimeError('substituted product service or method')


def resolve_routes(app, surface, *, service_types=None, session_type=None, capabilities=None):
    routes, cls = _definition(surface)
    allowed = {(s.verb, s.path): s for s in routes + BROWSER}
    found, owners, seen = {}, {}, set()
    if app.dependency_overrides or app.user_middleware:
        raise RuntimeError('substituted FastAPI dependencies or middleware')
    for route in app.router.routes:
        if type(route) is StarletteRoute and route.name in {'openapi','swagger_ui_html','swagger_ui_redirect','redoc_html'} and route.path in {'/openapi.json','/docs','/docs/oauth2-redirect','/redoc'}:
            continue
        if type(route) is not APIRoute or len(route.methods) != 1:
            raise RuntimeError('unexpected routing layer')
        item = allowed.get((next(iter(route.methods)), route.path))
        if item is None or item.slot in seen:
            raise RuntimeError('extra or ambiguous route')
        seen.add(item.slot)
        dep = _serving_dependant(route)
        receiver = BrowserEndpoints if item in BROWSER else cls
        owner = _bound(dep.call, receiver, item.method)
        if owners.setdefault(receiver, owner) is not owner:
            raise RuntimeError('mixed route receivers')
        found[item.slot] = dep.call
        if len(dep.dependencies) != int(bool(item.guard)):
            raise RuntimeError('wrong endpoint authorization')
        if item.guard:
            guard = dep.dependencies[0]
            if guard.dependencies or _bound(guard.call, cls, item.guard) is not owner:
                raise RuntimeError('wrong authorization guard')
            found[item.guard] = guard.call
    if set(owners) != {cls, BrowserEndpoints}:
        raise RuntimeError('missing wheel routes')
    ep, browser = owners[cls], owners[BrowserEndpoints]
    if service_types is not None:
        from .web_preview_execution import PreviewExecution
        services = (ep.svc, ep.p2) if surface == 'webtrade2' else (ep.svc,)
        for service, expected_type in zip(services, service_types, strict=True):
            _unshadowed(service, expected_type)
        if (services[-1].execute_preview.__func__ is not PreviewExecution.execute_preview or
                ep.capabilities is not capabilities):
            raise RuntimeError('substituted preview implementation or capabilities')
        _unshadowed(ep.sessions, session_type)
    expected = {s.slot for s in allowed.values() if not s.capability or getattr(ep.capabilities, s.capability)}
    if seen != expected:
        raise RuntimeError('missing route or wrong product capability')
    if (browser._desk is not ep._desk or ep.svc.desk is not ep._desk or
            getattr(ep, 'p2', ep.svc).desk is not ep._desk or browser.assets is not ep.assets):
        raise RuntimeError('substituted service adapter or snapshot')
    prefix = surface + '/'
    bodies = {}
    if type(browser.assets) is not MappingProxyType or set(browser.assets) != {k.removeprefix(prefix) for k in BROWSER_MANIFEST if k.startswith(prefix)}:
        raise RuntimeError('wrong response resources')
    for name, resource in browser.assets.items():
        key = prefix + name
        if type(resource) is not CheckedResource or type(resource.body) is not bytes or sha256(resource.body).hexdigest() != BROWSER_MANIFEST[key]:
            raise RuntimeError('substituted response resource')
        bodies['tradecore/browser_assets/' + key] = resource.body
    return found, bodies


def operation_status(desk, operation_id):
    status = getattr(desk, 'status', None)
    headers = {'Cache-Control': 'no-store'}
    if not callable(status):
        return JSONResponse({'available': False}, headers=headers)
    try:
        row = status(operation_id)
    except (OSError, ValueError, RuntimeError):
        return JSONResponse({'operation_id': operation_id, 'state': 'unknown'}, status_code=503, headers=headers)
    if not row.get('ok'):
        return JSONResponse({'operation_id': operation_id, 'state': 'unknown'}, status_code=404, headers=headers)
    public = {key: row[key] for key in ('operation_id','state','events','result') if key in row}
    return JSONResponse(public, headers=headers)
