import os
from contextlib import asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from time import perf_counter
from dotenv import load_dotenv
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pgvector.psycopg import register_vector_async
from backend.config import ROOT, load_config

TRACE = ContextVar("sql_trace", default=None)


@contextmanager
def trace_queries():
    events = []
    token = TRACE.set(events)
    try:
        yield events
    finally:
        TRACE.reset(token)


async def configure(conn):
    await register_vector_async(conn)
    await conn.commit()


class Database:
    def __init__(self, config=None):
        load_dotenv(ROOT / ".env")
        settings = (config or load_config()).database
        self.timeout = settings.pool_timeout
        self.pool = AsyncConnectionPool(
            conninfo=os.environ["DATABASE_URL"], open=False,
            min_size=settings.pool_min, max_size=settings.pool_max,
            timeout=self.timeout, configure=configure,
            kwargs={"row_factory": dict_row,
                    "options": f"-c timezone=UTC -c statement_timeout={settings.statement_timeout_ms}"})

    async def __aenter__(self):
        try:
            await self.pool.open(wait=True, timeout=self.timeout)
        except BaseException:
            await self.pool.close()
            raise
        return self

    async def __aexit__(self, *exc):
        await self.pool.close()

    @asynccontextmanager
    async def connection(self):
        async with self.pool.connection() as conn:
            yield conn

    async def query(self, sql, params=None, *, mode="all", conn=None, trace_params=None):
        if mode not in ("all", "one", "execute"):
            raise ValueError(f"Invalid query mode: {mode}")
        started = perf_counter()
        status = "error"
        try:
            async with self.connection() if conn is None else nullcontext(conn) as active:
                async with active.cursor() as cursor:
                    await cursor.execute(sql, params)
                    if mode == "all":
                        result = await cursor.fetchall()
                    elif mode == "one":
                        result = await cursor.fetchone()
                    else:
                        result = cursor.rowcount
            status = "success"
            return result
        finally:
            events = TRACE.get()
            if events is not None:
                events.append(dict(sql=sql, params=trace_params if trace_params is not None
                                   else "[redacted]" if params is not None else None,
                                   duration_ms=round((perf_counter()-started)*1000), status=status))