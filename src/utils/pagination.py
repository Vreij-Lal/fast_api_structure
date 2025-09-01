from typing import Optional, TypeVar

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.utils.paginated_response import PaginatedResponse

T = TypeVar("T", bound=BaseModel)


async def paginate_raw_query(
    session: AsyncSession,
    data_sql: str,
    count_sql: str,
    model: type[T],
    page: int,
    size: int,
    params: Optional[dict] = None,
) -> PaginatedResponse[T]:
    offset = (page - 1) * size
    query_params = {**(params or {}), "limit": size, "offset": offset}

    result = await session.execute(text(data_sql), query_params)
    data_rows = result.all()

    count_result = await session.execute(text(count_sql), params or {})
    total = count_result.scalar() or 0

    items = [model(**row._mapping) for row in data_rows]

    return PaginatedResponse[T](total=total, page=page, size=size, data=items)
