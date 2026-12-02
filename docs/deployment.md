# Local deployment

Copy `.env.example` to `.env`, set a unique local `POSTGRES_PASSWORD`, then run `docker compose up --build`. Compose starts Next.js, the Python API, Go gateway, Rust rules service, and PostgreSQL with pgvector. Service ports bind to localhost. Next.js proxies `/api/*` to Python for the browser workflow; Go proxies classification requests to Rust on a separate path.

The Python API reads local JSONL/Parquet files and stores review history in SQLite. It does not persist permits, predictions, or jobs to PostgreSQL. The Compose stack is for local research only. A production deployment requires authentication and authorization, managed secrets, network controls, backups, monitoring, and a tested database migration and recovery process.
