from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class LimitBodySize:
    """FastAPI reads the whole body before checking who sent it, so without this anyone
    could fill the disk. The server enforces that bodies match Content-Length."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            length = headers.get(b"content-length", b"0")
            if b"transfer-encoding" in headers:
                await _reject(411, "Content-Length is required")(scope, receive, send)
                return
            if not length.isdigit() or int(length) > self._max_bytes:
                await _reject(413, "request is too large")(scope, receive, send)
                return
        await self._app(scope, receive, send)


def _reject(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})
