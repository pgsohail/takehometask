# Legislation Intelligence Platform

A Dockerised Python service that ingests, stores, tracks changes in, and queries UK legislation from [legislation.gov.uk](https://www.legislation.gov.uk). Built to be AI-ready — every document is chunked into sections you can feed straight into an LLM.

---

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│  CLI / FastAPI                                           │
│  ┌──────────┐  ┌─────────┐  ┌──────────┐  ┌─────────┐  │
│  │  ingest  │  │  query  │  │  status  │  │  serve  │  │
│  └────┬─────┘  └────┬────┘  └────┬─────┘  └────┬────┘  │
│       │             │            │              │        │
│  ┌────▼─────────────▼────────────▼──────────────▼─────┐ │
│  │              SQLAlchemy Async ORM                   │ │
│  └────────────────────────┬────────────────────────────┘ │
└───────────────────────────│──────────────────────────────┘
                            │
                   ┌────────▼────────┐
                   │  PostgreSQL 15  │
                   │  JSONB · TSVECTOR│
                   └─────────────────┘
```

**Data flow:** `legislation.gov.uk` → Atom feed → `data.xml` → parse → upsert + diff → PostgreSQL

---

## Stack

| Layer        | Technology                      |
|--------------|---------------------------------|
| Language     | Python 3.11                     |
| API          | FastAPI + Uvicorn               |
| ORM          | SQLAlchemy 2.0 async            |
| Database     | PostgreSQL 15 (JSONB + TSVECTOR)|
| HTTP client  | httpx + tenacity retries        |
| XML parsing  | lxml                            |
| CLI          | Click + Rich                    |
| Config       | pydantic-settings               |

---

## Database Schema

| Table                  | Purpose                                         |
|------------------------|-------------------------------------------------|
| `legislation`          | Canonical record per act/instrument             |
| `legislation_versions` | Immutable XML snapshots on every content change |
| `legislation_sections` | Section-level chunks for RAG / embedding        |
| `change_history`       | Audit log of every detected change              |
| `ingestion_runs`       | Metadata for each ingestion job                 |

---

## Quick Start

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)

### 1 — Clone and configure

```bash
git clone <repo>
cd takehometask
cp .env.example .env   # defaults work out of the box
```

### 2 — Start services

```bash
docker compose up --build -d
```

This starts PostgreSQL and the API server (`http://localhost:8000`).

### 3 — Ingest legislation

```bash
docker compose run --rm app ingest --mode full
```

Add `--types ukpga,asp` to limit which types are fetched.

### 4 — Search

```bash
# CLI
docker compose run --rm app query "data protection"

# API
curl "http://localhost:8000/api/v1/search?q=data+protection"
```

### 5 — Browse the API

Open **http://localhost:8000/docs** for the interactive Swagger UI.

---

## CLI Reference

```bash
python main.py ingest   --mode [full|incremental] [--types ukpga,uksi]
python main.py query    "<text>" [--type ukpga] [--limit 10] [--format table|json|context]
python main.py status
python main.py serve    [--host 0.0.0.0] [--port 8000]
python main.py init-db
```

---

## API Endpoints

| Method | Path                                        | Description               |
|--------|---------------------------------------------|---------------------------|
| GET    | `/api/v1/legislation`                       | List all legislation      |
| GET    | `/api/v1/legislation/{identifier}`          | Single record             |
| GET    | `/api/v1/legislation/{identifier}/sections` | RAG-ready section chunks  |
| GET    | `/api/v1/legislation/{identifier}/changes`  | Change history            |
| GET    | `/api/v1/legislation/{identifier}/versions` | Version snapshots         |
| GET    | `/api/v1/search?q=...`                      | Full-text search          |
| GET    | `/api/v1/context?q=...`                     | AI context chunks         |
| GET    | `/api/v1/status`                            | System stats              |
| GET    | `/api/v1/runs`                              | Ingestion run history     |

---

## Sample Outputs

**Search**
```json
{
  "query": "data protection",
  "total": 3,
  "results": [
    {
      "identifier": "ukpga/2018/12",
      "title": "Data Protection Act 2018",
      "legislation_type": "ukpga",
      "year": 2018,
      "relevance_score": 0.0759
    }
  ]
}
```

**AI Context (`/api/v1/context?q=data+protection`)**
```json
{
  "query": "data protection",
  "total_chunks": 8,
  "context_chunks": [
    {
      "source_identifier": "ukpga/2018/12",
      "source_title": "Data Protection Act 2018",
      "section_number": "1",
      "section_title": "Overview",
      "content": "This Act makes provision about the processing of personal data...",
      "relevance_score": 0.0612
    }
  ]
}
```

**Status**
```json
{
  "total_legislation": 225,
  "total_sections": 4103,
  "total_changes": 12,
  "total_ingestion_runs": 3,
  "by_type": [
    {"type": "uksi", "count": 142},
    {"type": "ukpga", "count": 83}
  ]
}
```

---

## Design Decisions & Trade-offs

**PostgreSQL over a vector DB** — I chose PostgreSQL because `TSVECTOR` + `GIN` index covers keyword search well and removes an extra service dependency. The section chunks are already RAG-ready; adding `pgvector` later is one migration away.

**SHA-256 change detection** — I hash the raw XML rather than comparing field-by-field. It's fast and catches any change, including whitespace-only edits that a diff might miss. The `change_history` table then records what actually changed.

**Immutable version snapshots** — I store the full raw XML per version so the platform can replay state at any point in time without hitting the external API again.

**Rate-limited HTTP client** — I throttle requests to legislation.gov.uk (`RATE_LIMIT_DELAY=0.5 s`) and retry on transient failures with exponential back-off so the ingester is well-behaved as a citizen client.

**Async-first** — SQLAlchemy `asyncpg` + `httpx` means the ingestion loop never blocks on I/O, making it practical to ingest thousands of documents in a single run.

**Trade-off — no embedding model** — Semantic vector search is not included. The `/context` endpoint returns ranked text chunks that any external LLM call can consume directly.

---

## Configuration

Key variables in `.env`:

| Variable              | Default                        | Notes                          |
|-----------------------|--------------------------------|--------------------------------|
| `LEGISLATION_TYPES`   | `["ukpga","uksi","asp","asc"]` | JSON array of types to ingest  |
| `MAX_PAGES_PER_RUN`   | `5`                            | Pages fetched per type per run |
| `RATE_LIMIT_DELAY`    | `0.5`                          | Seconds between requests       |
| `LOG_LEVEL`           | `INFO`                         |                                |

---

## Stopping

```bash
docker compose down          # stop
docker compose down -v       # stop and wipe the database
```
