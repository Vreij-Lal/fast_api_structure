from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from src.app.dependencies import get_db
from src.users.models import UserCreate, UserLogin
from src.users.service import create_user, authenticate_user

from src.utils.exceptions import AppError
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse

router = APIRouter(prefix="/users", tags=["users"])


@router.post("/signup", response_model=GenericResponse[dict])
def api_signup(user: UserCreate, db: Session = Depends(get_db)):
    try:
        token = create_user(db, user)
        return JSONResponse(
            status_code=201,
            content=make_response({"token": token}, 201, "User created successfully."),
        )
    except AppError as e:
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, str(e)),
        )


@router.post("/login", response_model=GenericResponse[dict])
def api_login(creds: UserLogin, db: Session = Depends(get_db)):
    try:
        token = authenticate_user(db, creds.email, creds.password)
        return JSONResponse(
            status_code=200,
            content=make_response({"token": token}, 200, "Login successful."),
        )
    except AppError as e:
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, str(e)),
        )
