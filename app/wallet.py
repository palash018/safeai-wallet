from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from app.db import connect

MAX_AMOUNT_PAISE = 1_000_000_000


class WalletError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class Wallet:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def write(self):
        with closing(connect(self.path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    def create_account(self):
        account_id = str(uuid4())
        with self.write() as connection:
            connection.execute("INSERT INTO accounts (id) VALUES (?)", (account_id,))
        return {"account_id": account_id, "balance_paise": 0}

    def deposit(self, account_id: str, amount: int):
        with self.write() as connection:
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

    def transfer(self, source: str, destination: str, amount: int):
        if source == destination:
            raise WalletError(400, "INVALID_REQUEST", "Choose two different accounts.")

        transfer_id = str(uuid4())
        with self.write() as connection:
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
