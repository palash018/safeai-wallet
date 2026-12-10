# Wallet API implementation plan

Implement the core API and its two transfer tests first. Then add idempotency, verify concurrent transfers, and verify restart survival, in that order. Commit after each completed implementation step with a clear message. The time budget is about one hour. If time runs out, leave unfinished work out and record where implementation stopped in the README.

## Layout and dependencies

| Path | Responsibility |
|---|---|
| `app/main.py` | FastAPI routes, request validation, and application error responses |
| `app/wallet.py` | All money logic, including balance mutations, transfer records, and the transactions that contain them |
| `app/db.py` | SQLite connections and schema initialization |
| `tests/test_wallet.py` | In-process API tests and threaded concurrency tests |
| `pyproject.toml`, `uv.lock` | Python requirements and locked dependencies |
| `Makefile` | `make run` starts Uvicorn through uv. `make test` runs pytest through uv. |
| `README.md`, `.gitignore` | Usage, verification, design decisions, limitations, and local file exclusions |

Use FastAPI and Pydantic for request handling, Uvicorn for serving, the Python standard library's `sqlite3` for persistence, and pytest with HTTPX for tests. Use a SQLite file from the first step and an isolated temporary SQLite file for each test. Keep secrets, `.env` files, database files, and SQLite sidecar files out of the public repository. Deployment is out of scope for the planned work.

## Schema and validation

| Table | Fields and constraints |
|---|---|
| `accounts` | Server-generated UUID primary key, integer `balance_paise` required and defaulting to zero, and a check that the stored balance is an integer and non-negative |
| `transfers` | Server-generated UUID primary key, source and destination account IDs as foreign keys, and a positive integer `amount_paise`. Insert one row per successful transfer in the same transaction as both balance updates. |
| `idempotency_requests` | Key digest as primary key, request fingerprint, original HTTP status, and original JSON response body. Add during the idempotency step. |

Enable SQLite foreign keys on every connection. Accounts start at zero. Deposits and transfers require a strict JSON integer from 1 through 1,000,000,000 paise inclusive, equivalent to ₹1 crore per request. Use strict Pydantic integer validation so strings such as `"100"`, decimal representations such as `1.0`, and booleans are rejected. Reject extra fields, invalid UUIDs, and transfers to the same account.

## HTTP contract

| Endpoint | Request JSON | Success |
|---|---|---|
| `POST /accounts` | `{}` | `201 Created` with `{"account_id":"<uuid>","balance_paise":0}` |
| `POST /accounts/{account_id}/deposits` | `{"amount_paise":500}` | `200 OK` with `{"account_id":"<uuid>","balance_paise":500}` |
| `POST /transfers` | `{"from_account_id":"<uuid>","to_account_id":"<uuid>","amount_paise":200}` | `200 OK` with `{"transfer_id":"<uuid>","from_account_id":"<uuid>","to_account_id":"<uuid>","amount_paise":200,"from_balance_paise":300,"to_balance_paise":200}` |
| `GET /accounts/{account_id}/balance` | No body | `200 OK` with `{"account_id":"<uuid>","balance_paise":300}` |

Application errors have the shape `{"error":{"code":"INSUFFICIENT_FUNDS","message":"The source account has insufficient funds."}}`. Use client-safe messages and omit stack traces. FastAPI handles unknown routes and unsupported methods with its default responses.

| Status | Code | When it applies |
|---|---|---|
| `400 Bad Request` | `INVALID_REQUEST` | Malformed or missing required JSON, invalid fields or account IDs, identical source and destination, or an invalid idempotency header |
| `404 Not Found` | `ACCOUNT_NOT_FOUND` | A valid account ID does not exist. The transfer error identifies the missing account role. |
| `409 Conflict` | `INSUFFICIENT_FUNDS` | The source exists and the guarded debit updates zero rows. |
| `409 Conflict` | `IDEMPOTENCY_KEY_REUSED` | A saved key is presented with a different valid body, route, or target account. |
| `503 Service Unavailable` | `DATABASE_BUSY` | SQLite cannot obtain its lock within the configured wait. |
| `500 Internal Server Error` | `INTERNAL_ERROR` | An unexpected failure occurred. Return a generic message. |

## Atomic transfers and concurrency

Open a connection per operation, set a bounded busy timeout, and start writes with `BEGIN IMMEDIATE`. SQLite serializes writers to the file. Check that both accounts exist at the start of the transfer transaction. Return a missing-account refusal before changing either balance. Deduct in one conditional update that matches the source ID and requires the stored balance to cover the amount. A zero affected-row count means insufficient funds.

After a successful debit, credit the destination and insert the transfer record in the same transaction. Read the resulting balances for the success response and commit before replying. Any later failure rolls back the entire transaction.

## Idempotency

Accept an optional `Idempotency-Key` on all three write endpoints. Use a single key namespace and accept 1 to 128 visible ASCII characters without spaces. Validate the header, path, and body before looking up or saving a key. An invalid request returns `400` and does not consume the key.

Store a hash of the key and fingerprint the operation, path parameters, and validated body using canonical JSON. Equivalent JSON formatting yields the same fingerprint. If a saved key matches, replay the exact stored status and JSON, including the original transfer ID and balances. A different valid request using the same key returns `409`.

Look up the key and save the result under the same write transaction as the wallet operation. Check for business refusals before any balance changes so the refusal can be stored in the transaction. Save successful responses and business refusals such as missing accounts or insufficient funds. A fresh key is needed to attempt a refused operation against changed account state. Roll back on transient or unexpected failures so the key can be retried. Keep the lookup and replay logic reusable for other request types, such as repeated inbound messages. Logs exclude request bodies and full idempotency keys.

## Implementation and verification steps

1. **Core API and required tests.** Exercise account creation and deposits during setup. For a successful transfer, assert the returned balances, persisted balances, and exactly one matching transfer record. For a refused transfer, assert `409`, the error envelope, unchanged balances, and no transfer record. Include validation coverage for the maximum amount, values above it, strings, decimals, and booleans. Verify the two core tests fail when their respective behavior is broken. Restore the behavior and commit.
2. **Idempotency.** Test replay for all three writes, with no duplicated side effects. Cover different bodies or target accounts, an invalid request followed by a valid request using the same key, and a saved insufficient-funds refusal replayed after a deposit. Verify that a fresh key can succeed and a successful replay returns the original transfer record ID and balance snapshot. Commit.
3. **Concurrency.** Use threads, a start barrier, and in-process HTTP test clients over a shared temporary SQLite file. Use independent operation connections. Start more transfers from a single funded account than its balance can cover. Assert the exact counts of successful transfers and insufficient-funds refusals, non-negative balances, conservation of total paise, and one matching transfer record per success. To verify the concurrency test, temporarily use a deferred transaction and replace the guarded debit with a balance read, a Python sufficiency comparison, and an unconditional debit. Confirm sequential successful and refused transfers still pass. Synchronize competing workers after the read so they act on the same snapshot. Assert the concurrent test fails because the read-then-write path cannot produce the expected set of successes and clean refusals. Restore both protections, rerun the test, record the observed result in the README, and commit the verified changes.
4. **Restart survival.** Recreate the app and open new connections to the same test SQLite file. Verify persisted balances, the transfer record, and replay of a saved response without duplicating the transfer. Run these tests in process. Commit.
5. **Fresh-clone and documentation.** Clone into a temporary directory and verify `make test` and `make run` with Python and uv. Smoke-check the running server separately from the tests. Finish the README with run and test commands, the actual concurrency mutation check, design decisions, limitations, the stopping point, and one future change such as idempotency record expiry. If time remains, add the roughly ten-line `NOTES-frty2.md` on duplicate WhatsApp messages and resuming inspections after dropped calls. Commit the completed documentation.

Implementation begins after approval of this plan.
