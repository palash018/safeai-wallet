# safeai-wallet: A small wallet API

Backend work here is APIs other people build on. A wallet is a small example where correctness matters most.

Build a small wallet service. Accounts hold a balance in paise, and money moves between them.

## Core

- Create an account, deposit into it, transfer between two accounts, and read a balance
- A transfer can't take a balance below zero
- One test for a transfer that works and one for a transfer that's refused

## Stretches

- Idempotency keys, so a request sent twice has the effect of one
- A test that runs transfers at the same time and shows no money appears or disappears
- Data that survives a restart

## Approach

- A plan comes before any code. The plan may change after review.
- The core and its two tests come first. The stretches follow in this order: idempotency keys, the concurrent transfer test, restart survival.
- Data is stored in a SQLite file, which covers restart survival.
- The time budget is about one hour. Unfinished work is left out, and the README states where work stopped.
- The repository is public. It contains no secrets, `.env` files or database files.
- Deployment is out of scope unless everything else is finished.

## Done means

- `make run` starts the server and `make test` runs the tests on a fresh clone with Python and `uv` installed.
- Each test fails when the behaviour it covers is broken.
- All money logic is in one module.
- Commits are small, with clear messages.
- The README covers how to run, how to test, main design decisions, limitations, and one change planned for later. It describes only what is built.
- The project has been cloned into a temporary directory and run from there.
- The concurrency test has been checked by removing the locking, confirming the test fails, and restoring the locking. The README records this check.

## Context

The API is a simplified model of the backend for frty2. frty2 products include Assure, which runs video inspections, and WAWM, which connects AI assistants to WhatsApp and other chat apps. API callers are developers, and requests are often retried. This affects the wallet in a few ways:

- Errors use the shape `{"error": {"code": "INSUFFICIENT_FUNDS", "message": "..."}}` with a matching HTTP status. Responses contain no stack traces.
- Duplicate request handling is general enough to also apply to repeated inbound messages, not only transfers.
- Logs exclude request bodies and full idempotency keys.
- If time remains, `NOTES-frty2.md` (about ten lines) describes how the same ideas apply to duplicate WhatsApp messages and to resuming an inspection after a dropped call. No frty2 code is included.
