import json
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from sqlite3 import Connection
from uuid import uuid4

from app.db import connect

MAX_AMOUNT_PAISE = 1_000_000_000


class WalletError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code

    def body(self):
        return {"error": {"code": self.code, "message": str(self)}}


class Wallet:
    def __init__(self, path: Path):
        self.path = path

    def execute_write(
        self,
        operation: Callable[[Connection], dict],
        *,
        success_status: int,
        key: str | None,
        request_identity: dict,
    ) -> tuple[int, dict]:
        key_digest = fingerprint = None
        if key is not None:
            key_digest = sha256(key.encode("ascii")).hexdigest()
            canonical = json.dumps(request_identity, sort_keys=True, separators=(",", ":"))
            fingerprint = sha256(canonical.encode("utf-8")).hexdigest()

        with closing(connect(self.path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if key_digest is not None:
                saved = connection.execute(
                    "SELECT fingerprint, status, response_json FROM idempotency_requests "
                    "WHERE key_digest = ?",
                    (key_digest,),
                ).fetchone()
                if saved is not None:
                    saved_fingerprint, status, response_json = saved
                    if saved_fingerprint != fingerprint:
                        raise WalletError(
                            409, "IDEMPOTENCY_KEY_REUSED",
                            "This idempotency key was already used for a different request.",
                        )
                    return status, json.loads(response_json)

            try:
                body = operation(connection)
                status = success_status
            except WalletError as error:
                # Wallet refusals occur before any money or transfer record changes.
                status, body = error.status, error.body()

            if key_digest is not None:
                connection.execute(
                    "INSERT INTO idempotency_requests "
                    "(key_digest, fingerprint, status, response_json) VALUES (?, ?, ?, ?)",
                    (key_digest, fingerprint, status, json.dumps(body)),
                )
            return status, body

    def create_account(self, connection: Connection):
        account_id = str(uuid4())
        connection.execute("INSERT INTO accounts (id) VALUES (?)", (account_id,))
        return {"account_id": account_id, "balance_paise": 0}

    def deposit(self, connection: Connection, account_id: str, amount: int):
        row = connection.execute(
            "UPDATE accounts SET balance_paise = balance_paise + ? "
            "WHERE id = ? RETURNING balance_paise",
            (amount, account_id),
        ).fetchone()
        if row is None:
            raise WalletError(404, "ACCOUNT_NOT_FOUND", "Account does not exist.")
        return {"account_id": account_id, "balance_paise": row[0]}

    def balance(self, account_id: str):
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT balance_paise FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()
        if row is None:
            raise WalletError(404, "ACCOUNT_NOT_FOUND", "Account does not exist.")
        return {"account_id": account_id, "balance_paise": row[0]}

    def transfer(self, connection: Connection, source: str, destination: str, amount: int):
        transfer_id = str(uuid4())
        accounts = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM accounts WHERE id IN (?, ?)", (source, destination)
            )
        }
        if source not in accounts:
            raise WalletError(404, "ACCOUNT_NOT_FOUND", "Source account does not exist.")
        if destination not in accounts:
            raise WalletError(404, "ACCOUNT_NOT_FOUND", "Destination account does not exist.")

        debit = connection.execute(
            "UPDATE accounts SET balance_paise = balance_paise - ? "
            "WHERE id = ? AND balance_paise >= ?",
            (amount, source, amount),
        )
        if debit.rowcount == 0:
            raise WalletError(
                409, "INSUFFICIENT_FUNDS", "The source account has insufficient funds."
            )

        connection.execute(
            "UPDATE accounts SET balance_paise = balance_paise + ? WHERE id = ?",
            (amount, destination),
        )
        connection.execute(
            "INSERT INTO transfers (id, from_account_id, to_account_id, amount_paise) "
            "VALUES (?, ?, ?, ?)",
            (transfer_id, source, destination, amount),
        )
        balances = dict(
            connection.execute(
                "SELECT id, balance_paise FROM accounts WHERE id IN (?, ?)",
                (source, destination),
            )
        )

        return {
            "transfer_id": transfer_id,
            "from_account_id": source,
            "to_account_id": destination,
            "amount_paise": amount,
            "from_balance_paise": balances[source],
            "to_balance_paise": balances[destination],
        }
