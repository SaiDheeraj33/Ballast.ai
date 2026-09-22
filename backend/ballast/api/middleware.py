"""Request context (request id, structured access log, metrics), security headers, rate limiting."""

import time
import uuid

from prometheus_client import Counter, Histogram
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from structlog.contextvars import bind_contextvars, clear_contextvars

from ballast.config import get_settings
from ballast.logs import get_logger
from ballast.redis_client import get_redis

log = get_logger("api.access")

HTTP_REQUESTS = Counter("ballast_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "ballast_http_request_duration_seconds", "HTTP latency", ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        clear_contextvars()
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        bind_contextvars(request_id=request_id, service="api")
        start = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - start
        route = request.scope.get("route")
        route_path = getattr(route, "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route_path, response.status_code).inc()
        HTTP_LATENCY.labels(request.method, route_path).observe(elapsed)
        response.headers["X-Request-ID"] = request_id
        if not request.url.path.startswith(("/api/v1/health", "/metrics")) and "stream" not in request.url.path:
            log.info("http.request", method=request.method, path=request.url.path, status=response.status_code,
                     duration_ms=round(elapsed * 1000, 1))
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if get_settings().cookie_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window limiter per credential (or IP). Fails open if Redis is unavailable."""

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        if not path.startswith("/api/v1") or path.startswith("/api/v1/health") or "stream" in path:
            return await call_next(request)
        auth = request.headers.get("authorization", "")
        ident = auth[-24:] if auth else (request.client.host if request.client else "anon")
        window = int(time.time() // 60)
        key = f"rl:api:{ident}:{window}"
        limit = get_settings().rate_limit_api_per_minute
        try:
            redis = get_redis()
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 70)
        except Exception:  # noqa: BLE001
            return await call_next(request)
        if count > limit:
            return JSONResponse(
                {"error": {"code": "rate_limited", "message": "Too many requests", "details": {"limit_per_minute": limit}}},
                status_code=429,
                headers={"Retry-After": str(60 - int(time.time()) % 60)},
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - count))
        return response


async def check_login_rate(ip: str, email: str) -> bool:
    """Return True if allowed. Limits brute force per IP and per account."""
    limit = get_settings().rate_limit_login_per_minute
    window = int(time.time() // 60)
    try:
        redis = get_redis()
        for key in (f"rl:login:ip:{ip}:{window}", f"rl:login:acct:{email}:{window}"):
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 70)
            if count > limit:
                return False
    except Exception:  # noqa: BLE001
        return True
    return True
