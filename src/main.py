from fastapi import FastAPI
from sqlalchemy import text
from src.users.controller import router as user_router
from src.database.core import engine
from src.sql.migrations.migrations import (users,audit_logs)

app = FastAPI()
app.include_router(user_router)

@app.on_event("startup")
def apply_migrations():
    with engine.connect() as connection:
        connection.execute(text(users))
        connection.execute(text(audit_logs))

@app.get("/")
def root():
    return {"message": "CRUD FastAPI + raw SQL, migration runs automatically on startup"}
