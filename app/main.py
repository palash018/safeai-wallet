import re
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header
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


def idempotency_key(
    values: Annotated[list[str] | None, Header(alias="Idempotency-Key")] = None,
) -> str | None:
    if values is None:
        return None
    if len(values) != 1 or re.fullmatch(r"[!-~]{1,128}", values[0]) is None:
        raise WalletError(400, "INVALID_REQUEST", "The idempotency key is invalid.")
    return values[0]


WriteKey = Annotated[str | None, Depends(idempotency_key)]


def error_response(status: int, code: str, message: str):
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def validation_message(error: dict) -> str:
    kind = error["type"]
    if kind == "json_invalid":
        return "Request body must contain valid JSON."

    location = error["loc"]
    field = ".".join(str(part) for part in location[1:]) or "Request body"
    if kind == "missing":
        return f"{field} is required."
    if kind == "extra_forbidden":
        return f"{field} is not an allowed field."
    if field == "amount_paise":
        return f"amount_paise must be a whole number between 1 and {MAX_AMOUNT_PAISE}."
    if kind in {"uuid_type", "uuid_parsing"}:
        return f"{field} must be a valid UUID."
    if field == "Request body":
        return "Request body must be a JSON object."
    return f"{field} is invalid."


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
        return JSONResponse(status_code=error.status, content=error.body())

    @api.exception_handler(RequestValidationError)
    async def invalid_request(_request, error: RequestValidationError):
        message = " ".join(validation_message(issue) for issue in error.errors())
        return error_response(400, "INVALID_REQUEST", message)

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
    def create_account(body: CreateAccount, key: WriteKey):
        status, payload = wallet.execute_write(
            wallet.create_account,
            success_status=201,
            key=key,
            request_identity={"operation": "create_account", "body": body.model_dump(mode="json")},
        )
        return JSONResponse(status_code=status, content=payload)

    @api.post("/accounts/{account_id}/deposits")
    def deposit(account_id: UUID, body: Deposit, key: WriteKey):
        account = str(account_id)
        status, payload = wallet.execute_write(
            lambda connection: wallet.deposit(connection, account, body.amount_paise),
            success_status=200,
            key=key,
            request_identity={
                "operation": "deposit",
                "account_id": account,
                "body": body.model_dump(mode="json"),
            },
        )
        return JSONResponse(status_code=status, content=payload)

    @api.post("/transfers")
    def transfer(body: Transfer, key: WriteKey):
        source, destination = str(body.from_account_id), str(body.to_account_id)
        if source == destination:
            raise WalletError(400, "INVALID_REQUEST", "Choose two different accounts.")
        status, payload = wallet.execute_write(
            lambda connection: wallet.transfer(connection, source, destination, body.amount_paise),
            success_status=200,
            key=key,
            request_identity={"operation": "transfer", "body": body.model_dump(mode="json")},
        )
        return JSONResponse(status_code=status, content=payload)

    @api.get("/accounts/{account_id}/balance")
    def balance(account_id: UUID):
        return wallet.balance(str(account_id))

    return api


app = create_app()
