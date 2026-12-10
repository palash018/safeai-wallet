.PHONY: run test

run:
	uv run uvicorn app.main:app

test:
	uv run pytest
