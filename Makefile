PORT ?= 8000

.PHONY: run test

run:
	uv run uvicorn app.main:app --port "$(PORT)"

test:
	uv run pytest
