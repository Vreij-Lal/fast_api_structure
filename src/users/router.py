from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.dependencies import get_db
from src.users.service import create_user, authenticate_user
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse
from src.decorators.superadmin_decorator import require_superadmin
from src.app.dependencies import get_db
from src.users.models import UserCreate, UserLogin, TokenResponse
from src.users.service import create_user, authenticate_user
from src.decorators.superadmin_decorator import require_superadmin
from src.utils.response_builder import make_response

router = APIRouter(prefix="/users", tags=["users"])


@router.post(
    "/create",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def api_create_user(user: UserCreate, db: AsyncSession = Depends(get_db)):
    _, token_resp = await create_user(db, user)
    return JSONResponse(
        status_code=201,
        content=make_response(token_resp.dict(), 201, "User created successfully."),
    )


@router.post("/login", response_model=GenericResponse[TokenResponse])
async def api_login(creds: UserLogin, db: AsyncSession = Depends(get_db)):
    token_resp = await authenticate_user(db, creds.email, creds.password)
    return JSONResponse(
        status_code=200,
        content=make_response(token_resp.dict(), 200, "Login successful."),
    )
