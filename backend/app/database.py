import ssl
from urllib.parse import urlparse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.config import settings


def _build_connect_args(database_url: str) -> dict:
    """Use TLS for managed cloud DBs (Neon/Supabase/Render) and plain TCP for local Docker Postgres."""
    parsed = urlparse(database_url)
    host = (parsed.hostname or "").lower()
    is_local = host in ("", "localhost", "127.0.0.1", "postgres", "db")

    if is_local:
        return {}

    ssl_context = ssl.create_default_context()
    return {
        "ssl": ssl_context,
        "server_settings": {"jit": "off"},  # Neon / Supabase free-tier compatibility
    }


engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.ENVIRONMENT == "development",
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    connect_args=_build_connect_args(settings.DATABASE_URL),
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Create tables and apply idempotent schema updates, with retry logic for DB cold starts."""
    import asyncio
    import logging

    log = logging.getLogger(__name__)

    for attempt in range(1, 6):
        try:
            async with engine.begin() as conn:
                from app.models import User, Task, Job  # noqa: F401
                await conn.run_sync(Base.metadata.create_all)

            # Safely migrate existing Postgres enums/columns without Alembic downtime
            async with engine.connect() as conn:
                autocommit_conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
                await autocommit_conn.execute(
                    text("ALTER TYPE task_type_enum ADD VALUE IF NOT EXISTS 'TASK_DECOMPOSE'")
                )
                await autocommit_conn.execute(
                    text("ALTER TYPE task_type_enum ADD VALUE IF NOT EXISTS 'INPUT_PROFILE'")
                )
                await autocommit_conn.execute(
                    text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS webhook_url VARCHAR(1024)")
                )

            log.info("Database initialized successfully")
            return
        except Exception as e:
            log.warning(f"DB init attempt {attempt}/5 failed: {e}")
            if attempt < 5:
                await asyncio.sleep(attempt * 2)  # 2s, 4s, 6s, 8s
            else:
                raise
