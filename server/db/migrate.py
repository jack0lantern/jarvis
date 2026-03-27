"""Standalone migration runner: python -m server.db.migrate"""

import asyncio
import os
import sys

from dotenv import load_dotenv


async def main():
    load_dotenv(override=True)
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("DATABASE_URL not set", file=sys.stderr)
        sys.exit(1)

    from server.db.pool import create_pool, run_migrations

    pool = await create_pool(db_url)
    await run_migrations(pool)
    await pool.close()
    print("Migrations complete.")


if __name__ == "__main__":
    asyncio.run(main())
