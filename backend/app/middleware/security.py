"""ASGI HTTP security middleware: payload size caps, security headers, and rate-limit headers."""

import json
import logging
from collections.abc import Awaitable, Callable
from time import perf_counter

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.services.metrics_service import get_metrics_registry

access_logger = logging.getLogger("querylens.access")


class _BodyTooLargeError(Exception):
    """Internal control-flow signal raised when streamed request body exceeds allowed limit."""


class RequestSizeLimitMiddleware:
    """Pure ASGI middleware capping both Content-Length and streamed request body bytes."""

    def __init__(self, app: ASGIApp, max_body_bytes: int | None = None) -> None:
        self.app = app
        self._explicit_limit = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self._explicit_limit or get_settings().max_request_body_bytes
        raw_headers = dict(scope.get("headers", []))
        content_length_raw = raw_headers.get(b"content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw.decode("ascii"))
            except ValueError:
                await self._send_json_error(send, 400, "Invalid Content-Length header.")
                return
            if content_length > limit:
                await self._send_json_error(
                    send,
                    413,
                    f"Request body exceeds maximum allowed size of {limit} bytes.",
                )
                return

        total_bytes = 0

        async def limited_receive() -> Message:
            nonlocal total_bytes
            message = await receive()
            if message["type"] == "http.request":
                chunk = message.get("body", b"")
                total_bytes += len(chunk)
                if total_bytes > limit:
                    raise _BodyTooLargeError()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLargeError:
            await self._send_json_error(
                send,
                413,
                f"Request body exceeds maximum allowed size of {limit} bytes.",
            )

    @staticmethod
    async def _send_json_error(send: Send, status_code: int, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


async def apply_security_headers_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach HTTP security headers and propagate X-RateLimit-* response headers."""
    response = await call_next(request)
    headers = response.headers

    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    path = request.url.path
    if path.startswith("/api/"):
        headers.setdefault("Cache-Control", "no-store")
        headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")

    rate_headers = getattr(request.state, "rate_limit_headers", None)
    if isinstance(rate_headers, dict):
        for k, v in rate_headers.items():
            headers[str(k)] = str(v)

    return response


async def observability_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Measure HTTP request latency, record status metrics, and emit redacted access logs."""
    start = perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        duration_ms = round((perf_counter() - start) * 1000.0, 2)
        route_obj = request.scope.get("route")
        route_path = getattr(route_obj, "path", None)
        if not isinstance(route_path, str):
            route_path = (
                request.url.path if request.url.path in {"/health", "/metrics"} else "/unmatched"
            )
        get_metrics_registry().record_http_request(
            method=request.method,
            route=route_path,
            status_code=status_code,
            duration_ms=duration_ms,
        )
        access_logger.info(
            "http_request",
            extra={
                "http_method": request.method,
                "route": route_path,
                "status_code": status_code,
                "duration_ms": duration_ms,
            },
        )
