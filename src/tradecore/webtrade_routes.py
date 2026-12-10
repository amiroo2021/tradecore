"""Shared browser routes. Product construction supplies the execution policy and desk."""
from fastapi import Form, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from typing import Any, Dict, Optional
import html
import logging

from .web_registration import Route, operation_status
from .web_targets import valid_cancel_body
from .web_candles import SUPPORTED_TFS, fetch_candles

logger = logging.getLogger('webtrade')

ROUTES = (
    Route('GET', '/', 'root', 'root', None, None),
    Route('GET', '/login', 'login_get', 'login_get', None, None),
    Route('POST', '/login', 'login_post', 'login_post', None, None),
    Route('POST', '/logout', 'logout', 'logout', None, None),
    Route('GET', '/api/health', 'health', 'health', None, None),
    Route('GET', '/api/session', 'api_session', 'api_session', None, None),
    Route('GET', '/api/operations/{operation_id}', 'api_operation_status', 'api_operation_status', None, 'cross_frontend_status'),
    Route('GET', '/api/exchanges', 'api_exchanges', 'request', None, None),
    Route('GET', '/api/accounts', 'api_accounts', 'api_accounts', None, None),
    Route('GET', '/api/instruments/resolve', 'api_resolve', 'api_resolve', None, None),
    Route('GET', '/api/quote', 'api_quote', 'api_quote', None, None),
    Route('GET', '/api/candles', 'api_candles', 'api_candles', None, None),
    Route('GET', '/api/positions', 'api_positions', 'api_positions', None, None),
    Route('GET', '/api/orders', 'api_orders', 'api_orders', None, None),
    Route('GET', '/api/account/financials', 'api_account_financials', 'api_account_financials', None, None),
    Route('POST', '/api/position/set_tp', 'api_set_tp', 'api_set_tp', None, None),
    Route('POST', '/api/position/set_sl', 'api_set_sl', 'api_set_sl', None, None),
    Route('POST', '/api/position/close', 'api_close', 'api_close', None, None),
    Route('POST', '/api/orders/cancel_exact', 'api_cancel_group', 'api_cancel_group_exact', None, 'bound_management'),
    Route('POST', '/api/orders/cancel_group', 'api_cancel_group', 'api_cancel_group', None, None),
    Route('POST', '/api/trade/preview_order', 'api_preview_order', 'api_preview_order', None, None),
    Route('POST', '/api/trade/preview_ladder', 'api_preview_ladder', 'api_preview_ladder', None, None),
    Route('POST', '/api/trade/execute', 'api_trade_execute', 'execute_preview', None, None),
)


class WebTradeRoutes:
    def __init__(self, *, cfg, sessions, limiter, svc, assets, capabilities):
        self._desk = svc.desk
        self.cfg = cfg
        self.sessions = sessions
        self.limiter = limiter
        self.svc = svc
        self.assets = assets
        self.capabilities = capabilities

    def _client_key(self, request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for") or ""
        if fwd:
            return fwd.split(",")[0].strip()
        if request.client:
            return request.client.host or "unknown"
        return "unknown"

    def _session_token(self, request: Request) -> Optional[str]:
        raw = request.cookies.get(self.cfg.cookie_name)
        if not raw:
            return None
        # Browsers/jars may preserve optional quotes around cookie values.
        return raw.strip().strip('"')

    def _authenticated(self, request: Request) -> bool:
        return self.sessions.verify(self._session_token(request))

    def _set_session_cookies(self, resp: Response, token: str, csrf: str) -> None:
        resp.set_cookie(
            key=self.cfg.cookie_name,
            value=token,
            httponly=True,
            samesite="lax",
            secure=False,
            max_age=self.cfg.session_max_age_seconds,
            path="/",
        )
        # Readable by JS for double-submit CSRF header (not HttpOnly).
        resp.set_cookie(
            key="webtrade_csrf",
            value=csrf,
            httponly=False,
            samesite="lax",
            secure=False,
            max_age=self.cfg.session_max_age_seconds,
            path="/",
        )

    def _require_auth(self, request: Request) -> Optional[JSONResponse]:
        if self._authenticated(request):
            return None
        return JSONResponse(
            {"success": False, "error": {"code": "UNAUTHORIZED", "message": "Login required."}},
            status_code=401,
        )

    def _require_csrf(self, request: Request) -> Optional[JSONResponse]:
        denied = self._require_auth(request)
        if denied:
            return denied
        token = self._session_token(request)
        provided = request.headers.get("x-csrf-token") or request.headers.get("X-CSRF-Token")
        if not self.sessions.csrf_of(token):
            # Pre-CSRF or rotated-out session: force re-login rather than silent fail.
            return JSONResponse(
                {
                    "success": False,
                    "error": {
                        "code": "CSRF_SESSION_STALE",
                        "message": "Session is missing CSRF binding. Please log in again.",
                    },
                },
                status_code=403,
            )
        if not self.sessions.csrf_ok(token, provided):
            return JSONResponse(
                {"success": False, "error": {"code": "CSRF_FAILED", "message": "Invalid or missing CSRF token."}},
                status_code=403,
            )
        return None

    def _login_page(self, error: str = "") -> HTMLResponse:
        err_html = f"<p class='error'>{html.escape(error)}</p>" if error else ""
        body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>webtrade Login</title>
  <link rel="stylesheet" href="/static/style.css" />
</head>
<body class="login-body">
  <form class="login-card" method="post" action="/login" autocomplete="current-password">
    <h1>webtrade</h1>
    {err_html}
    <label>Password
      <input type="password" name="password" required autofocus />
    </label>
    <p class="hint">Hint: {html.escape(self.cfg.hint)}</p>
    <button type="submit">Login</button>
  </form>
</body>
</html>"""
        return HTMLResponse(body)

    def _app_page(self) -> Response:
        resp = self.assets["index.html"].response(Response)
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return resp

    async def root(self, request: Request) -> Response:
        if not self._authenticated(request):
            return self._login_page()
        return self._app_page()

    async def login_get(self, request: Request) -> Response:
        if self._authenticated(request):
            return RedirectResponse("/", status_code=303)
        return self._login_page()

    async def login_post(self, request: Request, password: str = Form(...)) -> Response:
        key = self._client_key(request)
        gate = self.limiter.check(key)
        if not gate.allowed:
            return self._login_page(gate.message)
        if not self.sessions.password_ok(password):
            self.limiter.record_failure(key)
            logger.info("webtrade login failure from %s", key)
            return self._login_page("Invalid password.")
        self.limiter.record_success(key)
        token, csrf = self.sessions.issue()
        resp = RedirectResponse("/", status_code=303)
        self._set_session_cookies(resp, token, csrf)
        return resp

    async def logout(self) -> Response:
        resp = RedirectResponse("/login", status_code=303)
        resp.delete_cookie(self.cfg.cookie_name, path="/")
        resp.delete_cookie("webtrade_csrf", path="/")
        return resp

    async def health(self) -> dict:
        return {"ok": True, "service": "webtrade", "phase": 2}

    async def api_session(self, request: Request) -> Response:
        denied = self._require_auth(request)
        if denied:
            return denied
        token = self._session_token(request)
        csrf = self.sessions.csrf_of(token)
        # Upgrade legacy self.sessions (valid auth cookie but no csrf claim) in place.
        if not csrf:
            token, csrf = self.sessions.issue()
            body = {"success": True, "authenticated": True, "capabilities": self.capabilities.as_dict(), "csrf": csrf, "rotated": True}
            resp = JSONResponse(body)
            self._set_session_cookies(resp, token, csrf)
            return resp
        return JSONResponse({"success": True, "authenticated": True, "capabilities": self.capabilities.as_dict(), "csrf": csrf, "rotated": False})

    def api_operation_status(self, request: Request, operation_id: str):
        denied = self._require_auth(request)
        if denied:
            return denied
        return operation_status(self.svc.desk, operation_id)

    async def api_exchanges(self, request: Request) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse({"success": True, "exchanges": self.svc.list_exchanges()})

    async def api_accounts(self, request: Request, exchange: str = Query(...)) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        accounts = self.svc.list_accounts(exchange)
        return JSONResponse({"success": True, "exchange": exchange, "accounts": accounts})

    async def api_resolve(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
        symbol: str = Query(...),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse(self.svc.resolve_instrument(exchange, account, symbol))

    async def api_quote(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
        symbol: str = Query(...),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse(self.svc.market_price(exchange, account, symbol))

    async def api_candles(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
        symbol: str = Query(...),
        tf: str = Query("15m"),
        limit: int = Query(300, ge=10, le=1000),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        err = self.svc.validate_exchange_account(exchange, account)
        if err:
            return JSONResponse(
                {"success": False, "error": {"code": err, "message": err.replace("_", " ").title()}, "candles": []},
                status_code=400,
            )
        resolved = self.svc.resolve_instrument(exchange, account, symbol)
        if not resolved.get("success") or not isinstance(resolved.get("instrument"), dict):
            return JSONResponse(
                {
                    "success": False,
                    "error": resolved.get("error")
                    or {"code": "INSTRUMENT_NOT_FOUND", "message": "Instrument unresolved."},
                    "requested_symbol": symbol,
                    "display": resolved.get("display") or f"{symbol} → unresolved",
                    "candles": [],
                    "timeframes": list(SUPPORTED_TFS),
                    "timing_ms": resolved.get("timing_ms"),
                },
                status_code=400,
            )
        native = str(resolved["instrument"].get("symbol") or "").strip()
        if not native:
            return JSONResponse(
                {
                    "success": False,
                    "error": {"code": "INSTRUMENT_NOT_FOUND", "message": "Resolver returned empty native symbol."},
                    "requested_symbol": symbol,
                    "display": f"{symbol} → unresolved",
                    "candles": [],
                },
                status_code=400,
            )
        payload = fetch_candles(exchange, account, native, tf, limit=limit, desk=self.svc.desk)
        payload["requested_symbol"] = symbol
        payload["native_symbol"] = native
        payload["display"] = resolved.get("display") or f"{symbol} → {native}"
        payload["resolved"] = True
        payload["format_meta"] = resolved.get("format_meta") or {}
        payload["timeframes"] = list(SUPPORTED_TFS)
        payload["resolve_timing_ms"] = resolved.get("timing_ms")
        payload["resolve_cache_hit"] = bool(resolved.get("cache_hit"))
        status = 200 if payload.get("success") else 400
        return JSONResponse(payload, status_code=status)

    async def api_positions(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse(self.svc.positions(exchange, account))

    async def api_orders(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse(self.svc.orders(exchange, account))

    async def api_account_financials(self,
        request: Request,
        exchange: str = Query(...),
        account: str = Query(...),
        force: int = Query(0, ge=0, le=1),
    ) -> JSONResponse:
        denied = self._require_auth(request)
        if denied:
            return denied
        return JSONResponse(self.svc.account_financials(exchange, account, force=bool(force)))

    async def _read_json(self, request: Request) -> Dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            return {}
        return body if isinstance(body, dict) else {}

    async def api_set_tp(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = self.svc.set_tp(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            str(body.get("price") or ""),
            **({"side": str(body.get("side") or ""), "target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_set_sl(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = self.svc.set_sl(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            str(body.get("price") or ""),
            **({"side": str(body.get("side") or ""), "target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_close(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = self.svc.close_position(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            **({"side": str(body.get("side") or ""), "target": {k: body[k] for k in ("ticket", "tickets") if k in body}} if self.capabilities.bound_management else {}),
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_cancel_group(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        if self.capabilities.bound_management and not valid_cancel_body(body, exact=request.url.path.endswith("/cancel_exact")):
            return JSONResponse({"success": False, "error": {"code": "INVALID_TARGET",
                                "message": "Invalid order ID selection."}}, status_code=400)
        out = self.svc.cancel_order_group(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            str(body.get("side") or ""),
            str(body.get("type") or body.get("order_type") or body.get("display_type") or "limit"),
            str(body.get("classification") or ""),
            body.get("order_ids") if self.capabilities.bound_management or isinstance(body.get("order_ids"), list) else None,
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_preview_order(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = self.svc.preview_order(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            str(body.get("side") or ""),
            str(body.get("order_type") or body.get("type") or "limit"),
            str(body.get("size") or body.get("volume") or ""),
            str(body.get("price") or ""),
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_preview_ladder(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = self.svc.preview_ladder(
            str(body.get("exchange") or ""),
            str(body.get("account") or ""),
            str(body.get("symbol") or ""),
            str(body.get("side") or ""),
            str(body.get("distribution") or ""),
            body.get("order_count"),
            str(body.get("total_size") or body.get("total_volume") or ""),
            str(body.get("start_price") or ""),
            str(body.get("end_price") or ""),
        )
        return JSONResponse(out, status_code=200 if out.get("success") else 400)

    async def api_trade_execute(self, request: Request) -> JSONResponse:
        denied = self._require_csrf(request)
        if denied:
            return denied
        body = await self._read_json(request)
        out = await run_in_threadpool(self.svc.execute_preview, str(body.get("preview_id") or ""))
        return JSONResponse(out, status_code=202 if out.get("status") in {"PENDING", "UNKNOWN"} else 200 if out.get("success") else 400)
