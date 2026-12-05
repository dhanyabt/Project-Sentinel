# Sentra AI — Third-Party Libraries, APIs, & Tools

## Backend & Automation (`backend/requirements.txt`)

- **FastAPI** (`0.115.6`) & **Uvicorn** (`0.32.1`) — REST API, WebSocket live stream, and ASGI server.
- **SQLAlchemy** (`2.0.36`), **psycopg** (`3.2.3`), **pgvector** (`0.3.6`) — ORM and Postgres/pgvector or SQLite persistence.
- **NetworkX** (`3.4.2`) — Trace-span service dependency graph construction and root-cause centrality scoring.
- **NumPy** (`2.1.3`) — Vector normalization, cosine similarity in local mode, and linear regression trend forecasting.
- **google-genai** (`1.2.0`) — Gemini 2.5 Flash/Pro structured RCA and Gemini embeddings (`gemini-embedding-001`) when enabled.
- **sentence-transformers** (`3.3.1`, optional fallback in Docker/Linux) — Local embedding fallback when `GEMINI_API_KEY` is absent.
- **docker** (`7.1.0`), **kubernetes** (`31.0.0`), **ansible-runner** (`2.4.0`, skipped on Windows due to `fcntl`) — Multi-target remediation adapters.
- **psutil** (`6.1.0`), **httpx** (`0.28.1`), **python-dotenv** (`1.0.1`), **prometheus-client** (`0.21.1`), **pydantic** (`2.10.3`).

## ML Worker (`ml-worker/requirements.txt`)

- **river** (`0.22.0`) — `MinMaxScaler`, `HalfSpaceTrees`, and `ADWIN` streaming concept-drift detection.
- **drain3** (`0.9.11`) — Online streaming log template mining.
- **scikit-learn** (`1.6.0`) — `DBSCAN` alert-storm clustering.

## Demo App & OpenTelemetry (`demo-app/requirements.txt`)

- **opentelemetry-api**, **opentelemetry-sdk**, **opentelemetry-exporter-otlp-proto-grpc** (`1.29.0`), **opentelemetry-instrumentation-fastapi** (`0.50b0`).

## Dashboard (`dashboard/package.json`)

- **React** (`18.3.1`), **TypeScript** (`5.6.3`), **Vite** (`5.4.11`), **Tailwind CSS** (`3.4.16`), **lucide-react** (`0.468.0`).

## Observability Stack (`infra/docker-compose.yml`, LGTM Mode)

- **OpenTelemetry Collector Contrib** (`0.114.0`), **Prometheus** (`v2.55.1`), **Loki** (`3.2.1`), **Tempo** (`2.6.1`), **Grafana** (`11.3.1`), **Node Exporter** (`v1.8.2`), **Blackbox Exporter** (`0.25.0`), **pgvector Postgres** (`pg16`).

## Development & AI Tools Used

- **pytest** (`9.2.0`), **ruff** (`0.17.6`).
- Built and verified with **Antigravity** (AI coding assistant) and optional **Google Gemini API** integration.
