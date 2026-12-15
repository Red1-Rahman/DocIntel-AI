# DocIntel-AI

Turns invoices and receipts — PDFs, scans, images and spreadsheets — into validated,
searchable JSON.

## What it does

- **Ingest** PDF, JPG/PNG/TIFF, XLSX/XLS/CSV uploads, with duplicate and malformed files rejected up front.
- **Read** digital text layers directly, OCR scanned pages, and normalise spreadsheet tables.
- **Extract** invoice fields where every value carries its own confidence and source evidence; unknown stays `null`.
- **Validate** totals, tax and dates in exact decimal arithmetic — never by the language model.
- **Serve** a REST API plus keyword and semantic search.

*In active development: ingestion, processing and the data layer are in place; the API,
extraction and web UI are landing next.*

## Stack

Python 3.12 · FastAPI · Pydantic v2 · SQLAlchemy 2 (async) + Alembic · PostgreSQL ·
Valkey + Taskiq · ChromaDB · PyMuPDF / Tesseract · Next.js + Tailwind (web UI)

## Getting started

Requires Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
uv sync --all-groups
cp .env.example .env      # then fill in the LLM endpoint
docker compose up -d      # postgres, valkey, chroma
make test
```

## Checks

```bash
make lint && make typecheck && make test
```

`make up` / `make down` manage the local infrastructure. `make migrate` applies database
migrations; `make eval` and `make openapi` arrive with the evaluation and API tasks.

## Layout

```
src/docintel/    ingestion, processing, extraction, validation, search, db, api
tests/           unit, integration and failure fixtures
migrations/      Alembic migrations
docs/            architecture, contracts, schema, evaluation
```

## Documentation

- [Error codes](docs/contracts/error-codes.md)
- [Database schema](docs/schema/database.md)

Further design notes live under `docs/`.

## License

Proprietary. © Redwan Rahman
