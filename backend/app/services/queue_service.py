import json
import logging
import time
from typing import Optional
from redis.asyncio import Redis
from app.config import settings

log = logging.getLogger(__name__)
_redis_client: Optional[Redis] = None


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


# Queue & Pub/Sub key constants
QUEUE_JOBS = "queue:jobs"
QUEUE_RUNNING = "queue:running"
QUEUE_DEAD = "queue:dead"
JOB_EVENTS_CHANNEL = "job_events"


def _priority_score(priority: int) -> float:
    """
    Score = (priority * 1e13) - current_timestamp_ms
    Higher priority = higher score = processed first (ZPOPMAX).
    Same priority: earlier submission processed first (lower timestamp = less subtracted).
    Using 1e13 ensures positive scores for all priorities 1..10 while preserving ms precision in float64.
    """
    return float(priority) * 1e13 - time.time() * 1000


async def enqueue(job_id: str, priority: int) -> None:
    r = get_redis()
    score = _priority_score(priority)
    await r.zadd(QUEUE_JOBS, {job_id: score})
    await r.hset(f"job:{job_id}:status", mapping={"status": "QUEUED", "progress": 0})


async def release_and_requeue(job_id: str, priority: int) -> None:
    """Expose a retry only after releasing the previous attempt's lock."""
    async with get_redis().pipeline(transaction=True) as pipe:
        pipe.delete(f"job:{job_id}:lock")
        pipe.srem(QUEUE_RUNNING, job_id)
        pipe.hset(f"job:{job_id}:status", mapping={"status": "QUEUED", "progress": 0})
        pipe.zadd(QUEUE_JOBS, {job_id: _priority_score(priority)})
        await pipe.execute()


async def dequeue() -> Optional[str]:
    """Atomically pop highest-priority job from queue."""
    r = get_redis()
    result = await r.zpopmax(QUEUE_JOBS, count=1)
    if not result:
        return None
    job_id = result[0][0]
    await r.sadd(QUEUE_RUNNING, job_id)
    return job_id


async def acquire_lock(job_id: str, ttl: int = 300) -> bool:
    """SET NX EX — returns True if lock acquired, False if already locked."""
    r = get_redis()
    result = await r.set(f"job:{job_id}:lock", "1", nx=True, ex=ttl)
    return result is True


async def is_job_locked(job_id: str) -> bool:
    """Check whether a worker still holds an active lock for this job."""
    r = get_redis()
    return (await r.exists(f"job:{job_id}:lock")) > 0


async def release_lock(job_id: str) -> None:
    r = get_redis()
    await r.delete(f"job:{job_id}:lock")
    await r.srem(QUEUE_RUNNING, job_id)


async def move_to_dead(job_id: str) -> None:
    """Move permanently failed job to dead letter queue."""
    r = get_redis()
    await r.zadd(QUEUE_DEAD, {job_id: time.time()})
    await r.srem(QUEUE_RUNNING, job_id)


async def remove_from_dead(job_id: str) -> None:
    """Remove a retried job from the dead letter queue."""
    r = get_redis()
    await r.zrem(QUEUE_DEAD, job_id)


async def get_dead_letter_jobs(limit: int = 50) -> list[dict]:
    """Inspect most recent permanently failed jobs in the dead letter queue."""
    r = get_redis()
    entries = await r.zrevrange(QUEUE_DEAD, 0, limit - 1, withscores=True)
    return [{"job_id": job_id, "failed_at_ts": score} for job_id, score in entries]


async def cancel_job(job_id: str) -> bool:
    """If job is in queue, remove atomically. Returns True if was in queue."""
    r = get_redis()
    removed = await r.zrem(QUEUE_JOBS, job_id)
    await r.srem(QUEUE_RUNNING, job_id)
    await r.zrem(QUEUE_DEAD, job_id)
    await r.delete(f"job:{job_id}:status", f"job:{job_id}:lock")
    return removed > 0


async def update_job_status(job_id: str, status: str, progress: int = 0) -> None:
    r = get_redis()
    await r.hset(
        f"job:{job_id}:status",
        mapping={"status": status, "progress": progress},
    )


async def get_job_redis_status(job_id: str) -> Optional[dict]:
    r = get_redis()
    data = await r.hgetall(f"job:{job_id}:status")
    return data if data else None


async def publish_job_event(payload: dict) -> None:
    """Publish job status event over Redis Pub/Sub so API processes can fan out via WebSockets."""
    try:
        r = get_redis()
        await r.publish(JOB_EVENTS_CHANNEL, json.dumps(payload))
    except Exception as exc:
        log.warning(f"Failed to publish job event to Redis Pub/Sub: {exc}")


async def check_idempotency(user_id: str, idempotency_key: str) -> Optional[str]:
    """Return existing job_id if the same user already submitted with this Idempotency-Key."""
    r = get_redis()
    return await r.get(f"idempotency:{user_id}:{idempotency_key}")


async def set_idempotency(user_id: str, idempotency_key: str, job_id: str, ttl: int = 86400) -> None:
    """Store idempotency mapping for 24 hours."""
    r = get_redis()
    await r.set(f"idempotency:{user_id}:{idempotency_key}", job_id, ex=ttl)


async def get_queue_depth() -> int:
    r = get_redis()
    return await r.zcard(QUEUE_JOBS)


async def get_queue_stats() -> dict:
    r = get_redis()
    pending = await r.zcard(QUEUE_JOBS)
    running = await r.scard(QUEUE_RUNNING)
    dead = await r.zcard(QUEUE_DEAD)
    return {"pending": pending, "running": running, "dead": dead}


async def set_worker_heartbeat(worker_id: str) -> None:
    r = get_redis()
    await r.set(f"worker:{worker_id}:heartbeat", "alive", ex=30)


async def get_active_workers() -> list[str]:
    r = get_redis()
    workers = []
    async for key in r.scan_iter("worker:*:heartbeat"):
        worker_id = key.split(":")[1]
        workers.append(worker_id)
    return workers


async def close_redis() -> None:
    global _redis_client
    if _redis_client:
        await _redis_client.aclose()
        _redis_client = None
