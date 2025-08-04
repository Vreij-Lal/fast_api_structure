import json
import logging
import re

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from src.utils.response_builder import make_response

logger = logging.getLogger("malicious-filter")
logging.basicConfig(level=logging.INFO)

malicious_patterns = [
    re.compile(r"<script", re.IGNORECASE),
    re.compile(r"href\s*=\s*['\"]javascript:", re.IGNORECASE),
    re.compile(r"src\s*=\s*['\"]javascript:", re.IGNORECASE),
    re.compile(r"\bon[a-zA-Z]{2,}\s*=", re.IGNORECASE),
    re.compile(r"\bOR\s+1\s*=\s*1\b", re.IGNORECASE),
    re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE),
    re.compile(r"\bUNION\s+SELECT\b", re.IGNORECASE),
    re.compile(r"<iframe", re.IGNORECASE),
    re.compile(r"eval\s*\(", re.IGNORECASE),
]


class BlockMaliciousPayloadMiddleware:
    def __init__(self, app: ASGIApp, max_depth: int = 5):
        self.app = app
        self.max_depth = max_depth

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)

        if request.method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        content_type = request.headers.get("content-type", "")
        if "application/json" not in content_type.lower():
            await self.app(scope, receive, send)
            return

        body = await request.body()
        if not body:
            await self.app(scope, receive, send)
            return

        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            await self.app(scope, receive, send)
            return

        def contains_malicious(value, depth=0) -> bool:
            if depth > self.max_depth:
                return False

            if isinstance(value, str):
                return any(pattern.search(value) for pattern in malicious_patterns)
            elif isinstance(value, dict):
                return any(contains_malicious(v, depth + 1) for v in value.values())
            elif isinstance(value, list):
                return any(contains_malicious(i, depth + 1) for i in value)
            return False

        if contains_malicious(data):
            logger.warning("Blocked malicious request to %s", str(request.url))
            """
            response = JSONResponse(
                status_code=400,
                content={
                    "detail": "Request blocked due to suspected malicious content."
                },
            )
            """
            response = JSONResponse(
                status_code=400,
                content=make_response(
                    None, 400, "Request blocked due to suspected malicious content."
                ),
            )
            await response(scope, receive, send)
            return

        async def receive_with_body() -> dict:
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, receive_with_body, send)
