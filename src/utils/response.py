from typing import Any

def make_response(data: Any, status: int, message: str) -> dict:
    return {
        "status": status,
        "data": data if data is not None else None,
        "message": message
    }