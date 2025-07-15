import contextvars

t_current_user_id: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "current_user_id", default=None
)


def get_current_user_id() -> int:
    uid = t_current_user_id.get()
    if uid is None:
        raise RuntimeError(
            "No current user in context – did you forget Depends(get_current_user)?"
        )
    return uid
