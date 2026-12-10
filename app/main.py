import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.db import SCHEMA, connect
from app.wallet import MAX_AMOUNT_PAISE, Wallet, WalletError


class CreateAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Deposit(CreateAccount):
    amount_paise: int = Field(strict=True, ge=1, le=MAX_AMOUNT_PAISE)


class Transfer(Deposit):
    from_account_id: UUID
    to_account_id: UUID


def error_response(status: int, code: str, message: str):
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app(database: Path = Path("wallet.sqlite3")) -> FastAPI:
    wallet = Wallet(database)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        with closing(connect(database)) as connection:
            connection.executescript(SCHEMA)
        yield

    api = FastAPI(lifespan=lifespan)

    @api.exception_handler(WalletError)
    async def wallet_error(_request, error: WalletError):
        return error_response(error.status, error.code, str(error))

    @api.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return error_response(400, "INVALID_REQUEST", "The request contains missing or invalid fields.")

    @api.exception_handler(sqlite3.Error)
    async def sqlite_error(_request, error: sqlite3.Error):
        code = getattr(error, "sqlite_errorcode", 0)
        if code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return error_response(503, "DATABASE_BUSY", "The database is busy. Retry the request.")
        return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")

    @api.exception_handler(Exception)
    async def unexpected_error(_request, _error):
        return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.")

    @api.post("/accounts", status_code=201)
    def create_account(body: CreateAccount):
        return wallet.create_account()

    @api.post("/accounts/{account_id}/deposits")
    def deposit(account_id: UUID, body: Deposit):
        return wallet.deposit(str(account_id), body.amount_paise)

    @api.post("/transfers")
    def transfer(body: Transfer):
        return wallet.transfer(str(body.from_account_id), str(body.to_account_id), body.amount_paise)

    @api.get("/accounts/{account_id}/balance")
    def balance(account_id: UUID):
        return wallet.balance(str(account_id))

    return api


app = create_app()
