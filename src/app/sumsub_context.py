from contextvars import ContextVar

sumsub_token:    ContextVar[str] = ContextVar("sumsub_token")
sumsub_secret:   ContextVar[str] = ContextVar("sumsub_secret")
sumsub_base_url: ContextVar[str] = ContextVar("sumsub_base_url")