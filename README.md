# safeai-wallet

A small SQLite-backed API for moving money between accounts in whole paise.

## Run and test

With Python 3.12 or later and uv installed, run `make run` to listen on `127.0.0.1:8000`. If that port is busy, run `make run PORT=8001`. Run `make test` for the in-process tests.

## API

Set `BASE_URL` to the running server. Run the account creation example twice and copy the returned IDs into `SOURCE` and `DESTINATION`.

```sh
BASE_URL=http://127.0.0.1:8000

# Create an account
curl -sS "$BASE_URL/accounts" -H 'Content-Type: application/json' -d '{}'

# Deposit 500 paise
curl -sS "$BASE_URL/accounts/$SOURCE/deposits" \
  -H 'Content-Type: application/json' -d '{"amount_paise":500}'

# Transfer 200 paise
curl -sS "$BASE_URL/transfers" -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: example-transfer-1' \
  -d "{\"from_account_id\":\"$SOURCE\",\"to_account_id\":\"$DESTINATION\",\"amount_paise\":200}"

# Read the source balance
curl -sS "$BASE_URL/accounts/$SOURCE/balance"
```

Deposits and transfers accept JSON integers from 1 to 1,000,000,000 paise. Application errors include an `error.code` and a client-safe `error.message`.

## Design and limits

- SQLite stores accounts, transfer records, and idempotency responses in `wallet.sqlite3`. Transfers check that both accounts exist, then use a conditional debit. The debit, credit, and transfer record commit together under `BEGIN IMMEDIATE`.
- All three write endpoints accept an optional `Idempotency-Key`. The key and response commit with the write. A matching request replays the original response, a different valid request with the same key returns `409`, and invalid requests leave the key available.
- SQLite permits one writer at a time. The service has no authentication or deployment configuration. Idempotency records accumulate. The next change would be a retention policy with an explicit retry window.

## Verification and stopping point

The core API and all three stretches are complete. Both Make targets were checked from a fresh clone. The in-process restart test reopens the same database and verifies that a keyed transfer replays without moving money again.

The threaded transfer test expects two successes and six insufficient-funds refusals. In three broken runs with plain `BEGIN` and a Python balance check followed by an unconditional debit, it got one success and seven `DATABASE_BUSY` responses each time. The production implementation passed. See [PROGRESS.md](PROGRESS.md) for the test results.
