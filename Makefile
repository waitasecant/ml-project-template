ifneq (,$(wildcard .env))
export UV_ENV_FILE := .env
endif

.PHONY: setup lint fmt test check eval up down costs

setup:
	uv sync
	uv run pre-commit install

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run pyright

fmt:
	uv run ruff check --fix .
	uv run ruff format .

test:
	uv run pytest

check: lint test

eval:
	@echo "No eval suite yet: add one under evals/ (see evals/README.md)."

up:
	docker compose up --build -d

down:
	docker compose down

costs:
	uv run python -m template_pkg.costs
