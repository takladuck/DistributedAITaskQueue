import asyncio
import json
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from app.config import settings
from app.database import init_db
from app.services.queue_service import get_redis, close_redis, JOB_EVENTS_CHANNEL
from app.services.ws_manager import manager
from app.routers import auth, tasks, jobs, metrics, ws

log = logging.getLogger(__name__)


async def _redis_pubsub_listener():
    """Subscribe to Redis Pub/Sub job events and fan out to connected WebSocket clients."""
    while True:
        pubsub = None
        try:
            r = get_redis()
            pubsub = r.pubsub()
            await pubsub.subscribe(JOB_EVENTS_CHANNEL)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                raw = message.get("data")
                if not raw:
                    continue
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                job_id = event.get("job_id")
                user_id = event.get("user_id")
                if job_id:
                    await manager.broadcast_job_update(job_id, event)
                await manager.broadcast_dashboard(event, user_id=user_id)
        except asyncio.CancelledError:
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(JOB_EVENTS_CHANNEL)
                    await pubsub.aclose()
                except Exception:
                    pass
            raise
        except Exception as exc:
            log.warning(f"Redis Pub/Sub listener reconnecting after error: {exc}")
            if pubsub is not None:
                try:
                    await pubsub.aclose()
                except Exception:
                    pass
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    r = get_redis()
    await r.ping()
    pubsub_task = asyncio.create_task(_redis_pubsub_listener())
    yield
    pubsub_task.cancel()
    try:
        await pubsub_task
    except asyncio.CancelledError:
        pass
    await close_redis()


limiter = Limiter(key_func=get_remote_address)

app = FastAPI(
    title="Distributed AI Task Queue",
    description="Production-grade distributed task queue with AI integration, Redis Pub/Sub WebSockets, and LLM observability",
    version="1.1.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(tasks.router)
app.include_router(jobs.router)
app.include_router(metrics.router)
app.include_router(ws.router)


@app.get("/health")
async def health():
    from app.services.queue_service import get_redis as _get_redis, get_active_workers
    from sqlalchemy import text
    from app.database import async_session_factory

    db_ok = False
    redis_ok = False
    workers_count = 0

    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        pass

    try:
        r = _get_redis()
        await r.ping()
        workers_count = len(await get_active_workers())
        redis_ok = True
    except Exception:
        pass

    return {
        "status": "ok" if (db_ok and redis_ok) else "degraded",
        "db": "ok" if db_ok else "error",
        "redis": "ok" if redis_ok else "error",
        "active_workers": workers_count,
    }


@app.get("/")
async def root():
    return {"message": "Distributed AI Task Queue API", "version": "1.1.0"}
