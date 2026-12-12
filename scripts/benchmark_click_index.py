"""Seed benchmark data and compare click-history plans with/without the index.

Run from the repository root after starting PostgreSQL and applying Alembic:
    python -m scripts.benchmark_click_index seed
    python -m scripts.benchmark_click_index benchmark
"""

import argparse
import asyncio
from uuid import uuid4

from sqlalchemy import text

from app.db.session import engine


async def seed(links_count: int, clicks_per_link: int) -> None:
    """Insert synthetic records using PostgreSQL set operations."""
    suffix = uuid4().hex[:8]
    async with engine.begin() as connection:
        user_result = await connection.execute(
            text("""
                INSERT INTO users (email, hashed_password)
                VALUES (:email, 'benchmark-placeholder')
                ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email
                RETURNING id
            """),
            {"email": f"benchmark-{suffix}@example.invalid"},
        )
        user_id = user_result.scalar_one()
        link_result = await connection.execute(
            text("""
                INSERT INTO links (original_url, short_code, user_id, is_active)
                SELECT 'https://example.com/benchmark/' || n,
                       'b' || :suffix || '_' || n,
                       :user_id, TRUE
                FROM generate_series(1, :count) AS n
                RETURNING id
            """),
            {"suffix": suffix, "user_id": user_id, "count": links_count},
        )
        ids = [row[0] for row in link_result]
        if not ids:
            return
        await connection.execute(
            text("""
                INSERT INTO clicks (link_id, clicked_at)
                SELECT link_id, now() - make_interval(secs => click_number)
                FROM unnest(CAST(:ids AS integer[])) AS u(link_id)
                CROSS JOIN generate_series(1, :clicks_per_link) AS g(click_number)
            """),
            {"ids": ids, "clicks_per_link": clicks_per_link},
        )
    print(f"Seeded {len(ids):,} links and {len(ids) * clicks_per_link:,} clicks.")


async def explain(connection, link_id: int, label: str) -> None:
    print(f"\n--- {label} ---")
    result = await connection.execute(
        text("""
            EXPLAIN (ANALYZE, BUFFERS, VERBOSE, SUMMARY)
            SELECT id, clicked_at
            FROM clicks
            WHERE link_id = :link_id
            ORDER BY clicked_at DESC
            LIMIT 100
        """),
        {"link_id": link_id},
    )
    for row in result:
        print(row[0])


async def benchmark() -> None:
    """Compare plans; roll back DDL so the existing index remains untouched."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            await connection.execute(text("ANALYZE clicks"))
            link_id = await connection.scalar(
                text("SELECT link_id FROM clicks GROUP BY link_id ORDER BY count(*) DESC LIMIT 1")
            )
            if link_id is None:
                raise RuntimeError("No click rows found. Run the seed command first.")
            await connection.execute(text("DROP INDEX IF EXISTS ix_clicks_link_id_clicked_at"))
            await explain(connection, link_id, "Before composite index")
            await connection.execute(text(
                "CREATE INDEX ix_clicks_link_id_clicked_at ON clicks (link_id, clicked_at)"
            ))
            await explain(connection, link_id, "After composite index")
        finally:
            await transaction.rollback()
    print("\nBenchmark transaction rolled back; the database schema was left unchanged.")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    seed_parser = subparsers.add_parser("seed", help="insert synthetic links and clicks")
    seed_parser.add_argument("--links", type=int, default=100_000)
    seed_parser.add_argument("--clicks-per-link", type=int, default=10)
    subparsers.add_parser("benchmark", help="compare EXPLAIN ANALYZE plans")
    args = parser.parse_args()
    if args.command == "seed":
        if args.links < 1 or args.clicks_per_link < 1:
            parser.error("--links and --clicks-per-link must be positive")
        await seed(args.links, args.clicks_per_link)
    else:
        await benchmark()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
