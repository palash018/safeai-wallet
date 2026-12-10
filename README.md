# safeai-wallet

A small SQLite-backed wallet API for creating accounts, depositing whole paise, transferring funds, and reading balances.

With Python 3.12 or later and uv installed, use `make run` to start the service and `make test` to run the in-process tests.

SQLite serializes writes with `BEGIN IMMEDIATE`. The transfer debit requires sufficient funds in its SQL predicate, and the debit, credit, and transfer record commit together. Idempotency keys replay the saved response and are stored in the same transaction as the operation. SQLite allows one writer at a time, and idempotency records currently have no expiry. An expiry policy is a future change.

The threaded concurrency test expects two successful transfers and six insufficient-funds refusals. In a temporary copy, changing to plain `BEGIN` and a Python balance check followed by an unconditional debit produced one success and seven `DATABASE_BUSY` responses in each of three runs. The normal implementation passed. See [PROGRESS.md](PROGRESS.md) for the check output.
