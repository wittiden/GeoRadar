import logging
import re
import time
import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var
from app.core.metrics import REQUEST_COUNT, REQUEST_IN_PROGRESS, REQUEST_LATENCY, path_label

logger = logging.getLogger("app.request")

# Принимаем только «безопасные» id от клиента, чтобы не пускать мусор в логи.
_RID_RE = re.compile(r"[A-Za-z0-9._-]{8,64}")


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp, quiet_paths: tuple[str, ...] = ("/health", "/ready")) -> None:
        self.app = app
        self.quiet_paths = quiet_paths  # пробы пишем на уровне DEBUG, чтобы не шуметь

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        method = scope["method"]
        measure = path != "/metrics"
        label = path_label(path)
        if measure:
            REQUEST_IN_PROGRESS.labels(method=method).inc()

        headers = dict(scope["headers"])
        rid = headers.get(b"x-request-id", b"").decode("latin-1")
        if not _RID_RE.fullmatch(rid):
            rid = uuid.uuid4().hex
        token = request_id_var.set(rid)

        start = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            logger.exception("unhandled exception")
            raise
        finally:
            duration = time.perf_counter() - start
            if measure:
                REQUEST_IN_PROGRESS.labels(method=method).dec()
                REQUEST_COUNT.labels(method=method, path=label, status=str(status)).inc()
                REQUEST_LATENCY.labels(method=method, path=label).observe(duration)
            level = (
                logging.DEBUG if path in self.quiet_paths and status < 400
                else logging.ERROR if status >= 500
                else logging.WARNING if status >= 400
                else logging.INFO
            )
            client = scope.get("client")
            logger.log(
                level,
                "request",
                extra={
                    "method": method,
                    "path": path,
                    "query": scope["query_string"].decode("latin-1"),
                    "status": status,
                    "duration_ms": round(duration * 1000, 2),
                    "client": client[0] if client else None,
                    "user_agent": headers.get(b"user-agent", b"").decode("latin-1") or None,
                },
            )
            request_id_var.reset(token)
