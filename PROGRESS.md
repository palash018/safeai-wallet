# Implementation progress

## Step 1 · Core API

- Built account creation, deposits, transfers, and balance reads over a SQLite file. Request amounts are strict JSON integers between 1 and 1,000,000,000 paise.
- Transfers check both account IDs before touching money. A conditional debit enforces sufficient funds in SQL. The debit, credit, and transfer record commit together so partial transfers roll back.
- Added in-process tests for successful and refused transfers, strict amount validation, the maximum amount, and a missing destination. All 10 tests passed. In temporary copies, skipping the credit and changing the insufficient-funds status each made the corresponding transfer test fail.

## Step 2 · Idempotency

- Added optional keys to all three write endpoints. Validated requests are fingerprinted with their operation and target. Matching retries replay the saved response, conflicts return `409`, and invalid requests leave keys available.
- Stored the key digest and response with the wallet write in the same transaction. This lets callers recover a lost response without repeating the operation. Business refusals are replayed because a retry should preserve the original outcome.
- Added replay, conflict, invalid-request, and refusal tests. A threaded duplicate-transfer test checked for one transfer record and one balance change. A forced key-insert failure checked that the whole transfer rolls back. All 19 tests passed with one Starlette test-client deprecation warning.

### Running tests in this sandbox

The sandbox denies the socket send used by asyncio to wake the in-process HTTP test client's event loop across threads. The sandbox runs used an external `sitecustomize.py` on `PYTHONPATH` that switches asyncio's local wake-up reader and writer to `os.read` and `os.write` on the existing socket pair. It changes neither the application nor the test suite, and is only needed where that socket operation is blocked. The sandbox also used an offline copy of the existing uv package cache. The normal command is `make test`.

## Step 3 · Concurrent transfers

- Added an in-process test with eight threads competing for a shared source balance of 500 paise. Each transfer requests 200 paise and has a distinct destination. The test requires two successes, six insufficient-funds refusals, a 100-paise source balance, the correct destination balances and transfer records, and conservation of all 500 paise.
- Verified the test against a temporary copy using plain `BEGIN`, a balance read, a Python sufficiency check, and an unconditional debit. The two sequential transfer tests still passed. For the concurrent runs, a barrier in the temporary copy made all eight requests read the balance before any attempted the debit. Seven requests hit SQLite write-lock contention and returned `503 DATABASE_BUSY`. The outcome-count assertion failed before the balance or record assertions.
- The working copy retained `BEGIN IMMEDIATE` and the conditional debit. Its full suite passed with the same Starlette warning.

The outcome assertion showed the same diff in all three broken runs:

```text
E     Differing items:
E     {(200, None): 1} != {(200, None): 2}
E     Left contains 1 more item:
E     {(503, 'DATABASE_BUSY'): 7}
E     Right contains 1 more item:
E     {(409, 'INSUFFICIENT_FUNDS'): 6}
```

```text
Broken run 1    1 failed, 1 warning in 0.28s
Broken run 2    1 failed, 1 warning in 0.29s
Broken run 3    1 failed, 1 warning in 0.29s
Full suite    20 passed, 1 warning in 0.94s
```

## Step 4 · Restart survival

- Added an in-process restart test. The first app creates and funds accounts, then makes a keyed transfer. After that app shuts down, a fresh app opens the same temporary SQLite file with new connections. Recreating the app exercises startup and storage without running a server.
- Verified the balances and exact transfer record after reopening the database. Replaying the key returned the original response and transfer ID, with both balances unchanged and exactly one transfer record.
- The full suite passed with the sandbox workaround. Pytest reported 21 passed and one Starlette test-client deprecation warning in 1.03s.

## Step 5 · Run options, validation, and documentation

- Added a `PORT` override to `make run` for machines where the default port 8000 is busy. A Make dry run confirmed the Uvicorn arguments for both the default and an override. The project owner had already verified both Make targets from a fresh clone.
- Made validation errors identify the field and its expected input while keeping the existing error envelope. Added a test covering a string amount, an invalid account UUID, and a missing amount.
- Finished the README with run and test instructions, four endpoint examples, design decisions, limitations, and the stopping point. Added [NOTES-frty2.md](NOTES-frty2.md) on duplicate WhatsApp messages and resuming dropped inspection calls.
- The full suite passed with the sandbox workaround. Pytest reported 22 passed and one Starlette test-client deprecation warning in 1.03s.
