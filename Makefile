.PHONY: install lint typecheck test test-all up down migrate eval openapi fe-lint fe-build

UV := uv run --all-groups

install:
	uv sync --all-groups

lint:
	$(UV) ruff check .
	$(UV) ruff format --check .

typecheck:
	$(UV) mypy src

test:
	$(UV) pytest -m "not slow"

test-all:
	$(UV) pytest

# Infrastructure. Needs Docker Desktop.
up:
	docker compose up -d --build

down:
	docker compose down

# Populated by T03 (alembic.ini), T12 (eval/run_eval.py) and the API task (OpenAPI dump).
migrate:
	$(UV) alembic upgrade head

eval:
	$(UV) python eval/run_eval.py

openapi:
	$(UV) python -m docintel.api.export_openapi

fe-lint:
	cd frontend && pnpm lint

fe-build:
	cd frontend && pnpm build
