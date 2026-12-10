# safeai-wallet

Small wallet API. Accounts hold a balance in paise, money moves between them. FastAPI + SQLite.

## Run

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
make run            # http://127.0.0.1:8000, or: make run PORT=8001
make test
```

## API

```sh
curl -X POST localhost:8000/accounts -H 'Content-Type: application/json' -d '{}'
curl -X POST localhost:8000/accounts/$A/deposits -H 'Content-Type: application/json' -d '{"amount_paise":500}'
curl -X POST localhost:8000/transfers -H 'Content-Type: application/json' -H 'Idempotency-Key: t1' \
  -d "{\"from_account_id\":\"$A\",\"to_account_id\":\"$B\",\"amount_paise\":200}"
curl localhost:8000/accounts/$A/balance
```

Amounts are whole paise, 1 to 1,000,000,000. Errors look like `{"error": {"code": "INSUFFICIENT_FUNDS", "message": "..."}}`.

## How it works

- Writes take the SQLite write lock up front (`BEGIN IMMEDIATE`). The debit only runs if the balance covers it (`WHERE balance_paise >= ?`), and the DB also refuses negative balances.
- Debit, credit and the transfer record commit together, or not at all.
- `Idempotency-Key` is optional on all writes. It's saved in the same transaction as the money change. Same key + same request replays the first response, refusals included. Same key + different request is a 409. Invalid requests don't use up the key.
- Data lives in `wallet.sqlite3`, so it survives restarts.

## Checked

- 22 tests: transfers, validation, idempotency, 8 threads racing for one balance, restart.
- Broke the transfer on purpose (plain `BEGIN`, read balance, check in Python, then debit). The concurrency test failed every time, with 7 of 8 requests getting `DATABASE_BUSY`. Put it back, tests pass. Details in PROGRESS.md.

## Not done

No auth. One writer at a time (SQLite). Idempotency keys never expire.

Next thing I'd change: move to Postgres with row locks so transfers between different accounts don't wait on each other.
