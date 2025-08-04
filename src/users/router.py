from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from src.app.dependencies import get_db
from src.users.service import create_user, authenticate_user
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse
from src.decorators.superadmin_decorator import require_superadmin
from src.app.dependencies import get_db
from src.users.models import UserCreate, UserLogin, TokenResponse
from src.users.service import create_user, authenticate_user, get_user_by_token
from src.decorators.superadmin_decorator import require_superadmin
from src.utils.response_builder import make_response

router = APIRouter(prefix="/users", tags=["users"])


@router.post(
    "/create",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def api_create_user(user: UserCreate, db: Session = Depends(get_db)):
    _, token_resp = create_user(db, user)
    return JSONResponse(
        status_code=201,
        content=make_response(token_resp.dict(), 201, "User created successfully."),
    )


@router.post("/login", response_model=GenericResponse[TokenResponse])
async def api_login(creds: UserLogin, db: Session = Depends(get_db)):
    token_resp = authenticate_user(db, creds.email, creds.password)
    return JSONResponse(
        status_code=200,
        content=make_response(token_resp.dict(), 200, "Login successful."),
    )
