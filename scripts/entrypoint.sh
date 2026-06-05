#!/usr/bin/env bash
# Docker container entrypoint.
# Waits for PostgreSQL to accept connections, initialises the schema,
# then delegates to the CLI command passed as arguments.

set -euo pipefail

POSTGRES_HOST="${POSTGRES_HOST:-postgres}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_USER="${POSTGRES_USER:-legislation}"
POSTGRES_DB="${POSTGRES_DB:-legislation_db}"

echo "==> Waiting for PostgreSQL at ${POSTGRES_HOST}:${POSTGRES_PORT} …"

MAX_WAIT=60
WAITED=0
until python - <<'EOF'
import sys, asyncpg, asyncio, os
async def check():
    try:
        conn = await asyncpg.connect(
            host=os.environ.get("POSTGRES_HOST", "postgres"),
            port=int(os.environ.get("POSTGRES_PORT", 5432)),
            user=os.environ.get("POSTGRES_USER", "legislation"),
            password=os.environ.get("POSTGRES_PASSWORD", "legislation"),
            database=os.environ.get("POSTGRES_DB", "legislation_db"),
        )
        await conn.close()
        sys.exit(0)
    except Exception:
        sys.exit(1)
asyncio.run(check())
EOF
do
  WAITED=$((WAITED + 2))
  if [ "$WAITED" -ge "$MAX_WAIT" ]; then
    echo "ERROR: PostgreSQL did not become ready within ${MAX_WAIT}s. Exiting."
    exit 1
  fi
  echo "    PostgreSQL not ready yet — retrying in 2s … (${WAITED}s elapsed)"
  sleep 2
done

echo "==> PostgreSQL is ready."
echo "==> Initialising database schema …"
python main.py init-db
echo "==> Schema ready."

echo "==> Starting: python main.py $*"
exec python main.py "$@"
