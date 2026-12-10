"""Shared browser routes. Product construction supplies the execution policy and desk."""
from fastapi import Form, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from typing import Any, Dict, Optional
import html
import logging

from .web_registration import Route, operation_status
from .web_targets import valid_cancel_body

logger = logging.getLogger('webtrade2')

ROUTES = (
    Route('GET', '/', 'root', 'root', None, None),
    Route('GET', '/health', 'health', 'health_alias', None, None),
    Route('GET', '/api/health', 'health', 'health', None, None),
    Route('GET', '/api/session', 'api_session', 'api_session', 'require_auth', None),
    Route('POST', '/login', 'login', 'login', None, None),
    Route('POST', '/logout', 'logout', 'logout', None, None),
    Route('GET', '/api/operations/{operation_id}', 'api_operation_status', 'api_operation_status', 'require_auth', 'cross_frontend_status'),
    Route('GET', '/api/exchanges', 'api_exchanges', 'request', 'require_auth', None),
    Route('GET', '/api/exchanges/{exchange}/accounts', 'api_accounts', 'api_accounts', 'require_auth', None),
    Route('GET', '/api/exchanges/{exchange}/capabilities', 'api_caps', 'api_caps', 'require_auth', None),
    Route('GET', '/api/markets', 'api_markets', 'api_markets', 'require_auth', None),
    Route('GET', '/api/account/state', 'api_account_state', 'api_account_state', 'require_auth', None),
    Route('GET', '/api/market_price', 'api_market_price', 'api_market_price', 'require_auth', None),
    Route('GET', '/api/candles', 'api_candles', 'api_candles', 'require_auth', None),
    Route('POST', '/api/ladder/preview', 'api_ladder_preview', 'api_ladder_preview', 'require_csrf', None),
    Route('GET', '/api/phase2', 'api_phase2', 'api_phase2', 'require_auth', None),
    Route('GET', '/api/phase2/capabilities', 'api_phase2_caps', 'api_phase2_caps', 'require_auth', None),
    Route('POST', '/api/trade/preview_order', 'api_preview_order', 'api_preview_order', 'require_csrf', None),
    Route('POST', '/api/trade/preview_ladder', 'api_preview_ladder', 'api_preview_ladder', 'require_csrf', None),
    Route('POST', '/api/trade/execute', 'api_trade_execute', 'execute_preview', 'require_csrf', None),
    Route('POST', '/api/position/set_tp', 'api_set_tp', 'api_set_tp', 'require_csrf', None),
    Route('POST', '/api/position/set_sl', 'api_set_sl', 'api_set_sl', 'require_csrf', None),
    Route('POST', '/api/position/close', 'api_close', 'api_close', 'require_csrf', None),
    Route('POST', '/api/orders/cancel_exact', 'api_cancel_group', 'api_cancel_group_exact', 'require_csrf', 'bound_management'),
    Route('POST', '/api/orders/cancel_group', 'api_cancel_group', 'api_cancel_group', 'require_csrf', None),
)


class WebTrade2Routes:
    def __init__(self, *, cfg, sessions, limiter, svc, assets, capabilities, p2):
        self._desk = svc.desk
        self.cfg = cfg
        self.sessions = sessions
        self.limiter = limiter
        self.svc = svc
        self.assets = assets
        self.capabilities = capabilities
        self.p2 = p2

    def session_token(self, request: Request) -> Optional[str]:
        return request.cookies.get(self.cfg.cookie_name)

    def require_auth(self, request: Request) -> str:
        token = self.session_token(request)
        if not self.sessions.verify(token):
            raise HTTPException(status_code=401, detail="AUTH_REQUIRED")
        return str(token)

    def require_csrf(self, request: Request, x_csrf_token: Optional[str] = Header(default=None)) -> str:
        token = self.require_auth(request)
        supplied = x_csrf_token or request.cookies.get(self.cfg.csrf_cookie_name)
        if not self.sessions.csrf_ok(token, supplied):
            raise HTTPException(status_code=403, detail="CSRF_FAILED")
        return token

    def root(self) -> Response:
        # index.html must not be cached: it's the entry point that pulls in
        # all CSS/JS. When the app changes, iOS Safari will hold onto a
        # cached copy otherwise, and the user sees the old markup (e.g. a
        # removed FILLS tab) even after the disk file is updated. The
        # bundled CSS / JS files are version-controlled by content hash
        # queries and stay cacheable on their own.
        resp = self.assets["index.html"].response(Response)
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
        return resp

    def health(self) -> dict:
        return {
            "ok": True,
            "service": "webtrade2",
            "phase": 2,
            "read_only": not self.p2.write_enabled,
            "write_enabled": self.p2.write_enabled,
            "dry_run": self.p2.dry_run,
        }

    def api_session(self, request: Request) -> dict:
        token = self.session_token(request)
        return {
            "authenticated": True, "capabilities": self.capabilities.as_dict(),
            "csrf": self.sessions.csrf_of(token),
            "phase": 2,
            "read_only": not self.p2.write_enabled,
            "write_enabled": self.p2.write_enabled,
            "dry_run": self.p2.dry_run,
        }

    def login(self, request: Request, password: str = Form(...)) -> Response:
        client_key = request.client.host if request.client else "unknown"
        gate = self.limiter.check(client_key)
        if not gate.allowed:
            return JSONResponse({"success": False, "error": gate.message}, status_code=429)
        if not self.cfg.password or not self.sessions.password_ok(password):
            self.limiter.record_failure(client_key)
            return JSONResponse({"success": False, "error": "INVALID_PASSWORD"}, status_code=401)
        self.limiter.record_success(client_key)
        token, csrf = self.sessions.issue()
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(self.cfg.cookie_name, token, httponly=True, secure=False, samesite="lax", max_age=self.cfg.session_max_age_seconds)
        response.set_cookie(self.cfg.csrf_cookie_name, csrf, httponly=False, secure=False, samesite="lax", max_age=self.cfg.session_max_age_seconds)
        return response

    def logout(self) -> Response:
        response = RedirectResponse(url="/", status_code=303)
        response.delete_cookie(self.cfg.cookie_name)
        response.delete_cookie(self.cfg.csrf_cookie_name)
        return response

    def api_operation_status(self, operation_id: str):
        return operation_status(self.svc.desk, operation_id)

    def api_exchanges(self) -> dict:
        return self.svc.exchanges()

    def api_accounts(self, exchange: str) -> dict:
        return self.svc.accounts(exchange)

    def api_caps(self, exchange: str) -> dict:
        return self.svc.capability_description(exchange)

    def api_markets(self, exchange: str, account: str, market_type: str = "futures",
                    search: str = "", sort: str = "volume") -> dict:
        return self.svc.markets(exchange, account, market_type, search, sort=sort)

    def api_account_state(self, exchange: str, account: str) -> dict:
        return self.svc.account_state(exchange, account)

    def api_market_price(self, exchange: str, account: str, symbol: str, market_type: str = "futures") -> dict:
        return self.svc.market_price(exchange, account, symbol, market_type)

    def api_candles(self, exchange: str, account: str, symbol: str, interval: str = "1h", limit: int = 120, market_type: str = "futures") -> dict:
        return self.svc.candles(exchange, account, symbol, interval, limit, market_type)

    async def api_ladder_preview(self, request: Request) -> dict:
        body = await request.json()
        return self.svc.preview_ladder(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            market_type=str(body.get("market_type") or "futures"),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or "buy"),
            distribution=str(body.get("distribution") or "uniform"),
            order_count=int(body.get("order_count") or 0),
            total_size=str(body.get("total_size") or "0"),
            start_price=str(body.get("start_price") or "0"),
            end_price=str(body.get("end_price") or "0"),
        )

    async def _read_json(self, request: Request) -> Dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            return {}
        return body if isinstance(body, dict) else {}

    def _send(self, result: Dict[str, Any]) -> JSONResponse:
        # If the service signalled an HTTP gate (423), honor it.
        if isinstance(result, dict) and "_http_status" in result:
            status = int(result.pop("_http_status"))
            return JSONResponse(result, status_code=status)
        ok = bool(result.get("success"))
        return JSONResponse(result, status_code=202 if result.get("status") in {"PENDING", "UNKNOWN"} else 200 if ok else 400)

    def api_phase2(self) -> dict:
        return self.p2.phase2_status()

    def api_phase2_caps(self, exchange: str = Query(...)) -> dict:
        return self.p2.phase2_capabilities(exchange)

    async def api_preview_order(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = self.p2.preview_order(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or "buy"),
            order_type=str(body.get("order_type") or body.get("type") or "limit"),
            size=str(body.get("size") or body.get("volume") or ""),
            price=str(body.get("price") or ""),
            market_type=str(body.get("market_type") or "futures"),
            reduce_only=bool(body.get("reduce_only") or False),
        )
        return self._send(out)

    async def api_preview_ladder(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = self.p2.preview_ladder(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or "buy"),
            distribution=str(body.get("distribution") or "uniform"),
            order_count=body.get("order_count"),
            total_size=str(body.get("total_size") or body.get("total_volume") or "0"),
            start_price=str(body.get("start_price") or "0"),
            end_price=str(body.get("end_price") or "0"),
            market_type=str(body.get("market_type") or "futures"),
            reduce_only=bool(body.get("reduce_only") or False),
        )
        return self._send(out)

    async def api_trade_execute(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = await run_in_threadpool(self.p2.execute_preview, str(body.get("preview_id") or ""))
        return self._send(out)

    async def api_set_tp(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = self.p2.set_tp(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or ""),
            **({"target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
            price=str(body.get("price") or ""),
        )
        return self._send(out)

    async def api_set_sl(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = self.p2.set_sl(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or ""),
            **({"target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
            price=str(body.get("price") or ""),
        )
        return self._send(out)

    async def api_close(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        out = self.p2.close_position(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or ""),
            **({"target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
        )
        return self._send(out)

    async def api_cancel_group(self, request: Request) -> JSONResponse:
        body = await self._read_json(request)
        if self.capabilities.bound_management and not valid_cancel_body(body, exact=request.url.path.endswith("/cancel_exact")):
            return JSONResponse({"success": False, "error": {"code": "INVALID_TARGET",
                                "message": "Invalid order ID selection."}}, status_code=400)
        out = self.p2.cancel_order_group(
            exchange=str(body.get("exchange") or ""),
            account=str(body.get("account") or ""),
            symbol=str(body.get("symbol") or ""),
            side=str(body.get("side") or "buy"),
            order_type=(str(body.get("classification") or body.get("order_type") or body.get("type") or body.get("display_type") or "limit")
                        if self.capabilities.bound_management else str(body.get("order_type") or body.get("type") or "limit")),
            order_ids=body.get("order_ids") if self.capabilities.bound_management or isinstance(body.get("order_ids"), list) else None,
        )
        return self._send(out)
