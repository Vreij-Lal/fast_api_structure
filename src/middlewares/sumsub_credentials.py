import json
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from src.app.config import settings
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url


class SumsubCredentialsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        try:
            body = await request.body()
            payload = json.loads(body)
            client_id = payload.get("clientId", "")
        except Exception:
            client_id = ""

        if client_id == "damanmarkets.com_182539":
            sumsub_token.set(settings.daman_markets_sumsub_app_token)
            sumsub_secret.set(settings.daman_markets_sumsub_secret)
            sumsub_base_url.set("https://api.uae.sumsub.com")
        elif client_id == "daman.ae_51101":
            sumsub_token.set(settings.daman_securities_sumsub_app_token)
            sumsub_secret.set(settings.daman_securities_sumsub_secret)
            sumsub_base_url.set("https://api.sumsub.com")
        elif client_id == "damanmarkets_seychelles":
            sumsub_token.set(settings.daman_seychelles_sumsub_app_token)
            sumsub_secret.set(settings.daman_seychelles_sumsub_secret)
            sumsub_base_url.set("https://api.sumsub.com")

        return await call_next(request)