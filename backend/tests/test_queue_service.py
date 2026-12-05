import json
from unittest.mock import MagicMock, patch
import pytest


@pytest.fixture
def mock_redis():
    """In-memory mock of Redis operations for queue service."""
    sorted_set = {}
    running_set = set()
    dead_set = {}
    locks = {}
    hashes = {}
    kv_store = {}
    published = []

    redis = MagicMock()

    async def zadd(key, mapping):
        target = dead_set if "dead" in key else sorted_set
        for k, v in mapping.items():
            target[k] = v
        return len(mapping)

    async def zpopmax(key, count=1):
        if not sorted_set:
            return []
        top = sorted(sorted_set.items(), key=lambda x: x[1], reverse=True)[:count]
        for job_id, _ in top:
            del sorted_set[job_id]
        return top

    async def zcard(key):
        if "running" in key:
            return len(running_set)
        if "dead" in key:
            return len(dead_set)
        return len(sorted_set)

    async def zrem(key, member):
        target = dead_set if "dead" in key else sorted_set
        if member in target:
            del target[member]
            return 1
        return 0

    async def zrevrange(key, start, end, withscores=False):
        items = sorted(dead_set.items(), key=lambda x: x[1], reverse=True)
        sliced = items[start : end + 1 if end != -1 else None]
        return sliced if withscores else [k for k, _ in sliced]

    async def sadd(key, member):
        running_set.add(member)

    async def srem(key, member):
        running_set.discard(member)

    async def scard(key):
        return len(running_set)

    async def redis_set(key, value, nx=False, ex=None):
        if nx and key in locks:
            return None
        if key.startswith("job:") and key.endswith(":lock"):
            locks[key] = value
        else:
            kv_store[key] = value
        return True

    async def redis_get(key):
        return kv_store.get(key)

    async def exists(key):
        return 1 if key in locks else 0

    async def delete(*keys):
        for key in keys:
            locks.pop(key, None)
            hashes.pop(key, None)

    async def hset(key, mapping=None, **kwargs):
        if mapping:
            hashes[key] = mapping
        hashes[key] = {**hashes.get(key, {}), **kwargs}

    async def hgetall(key):
        return hashes.get(key, {})

    async def publish(channel, message):
        published.append((channel, message))
        return 1

    async def ping():
        return True

    async def scan_iter(pattern):
        return
        yield

    redis.zadd = zadd
    redis.zpopmax = zpopmax
    redis.zcard = zcard
    redis.zrem = zrem
    redis.zrevrange = zrevrange
    redis.sadd = sadd
    redis.srem = srem
    redis.scard = scard
    redis.set = redis_set
    redis.get = redis_get
    redis.exists = exists
    redis.delete = delete
    redis.hset = hset
    redis.hgetall = hgetall
    redis.publish = publish
    redis.ping = ping
    redis.scan_iter = scan_iter
    return redis, sorted_set, running_set, locks, dead_set, published


@pytest.mark.asyncio
async def test_enqueue_adds_to_sorted_set(mock_redis):
    redis_mock, sorted_set, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import enqueue
        await enqueue("job-abc", priority=7)
        assert "job-abc" in sorted_set
        score = sorted_set["job-abc"]
        assert 6.5e13 < score < 7e13


@pytest.mark.asyncio
async def test_dequeue_returns_highest_priority(mock_redis):
    redis_mock, _, running_set, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import enqueue, dequeue
        await enqueue("low-priority", priority=2)
        await enqueue("high-priority", priority=9)
        job_id = await dequeue()
        assert job_id == "high-priority"
        assert "high-priority" in running_set


@pytest.mark.asyncio
async def test_dequeue_empty_returns_none(mock_redis):
    redis_mock, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import dequeue
        assert await dequeue() is None


@pytest.mark.asyncio
async def test_lock_prevents_double_acquisition(mock_redis):
    redis_mock, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import acquire_lock, is_job_locked
        first = await acquire_lock("job-xyz")
        second = await acquire_lock("job-xyz")
        assert first is True
        assert second is False
        assert await is_job_locked("job-xyz") is True


@pytest.mark.asyncio
async def test_release_lock_removes_lock(mock_redis):
    redis_mock, _, running_set, locks, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import acquire_lock, release_lock
        await acquire_lock("job-release")
        running_set.add("job-release")
        await release_lock("job-release")
        assert "job:job-release:lock" not in locks
        assert "job-release" not in running_set


@pytest.mark.asyncio
async def test_dead_letter_queue_lifecycle(mock_redis):
    redis_mock, _, running_set, _, dead_set, _ = mock_redis
    running_set.add("dead-job")

    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import move_to_dead, get_dead_letter_jobs, remove_from_dead
        await move_to_dead("dead-job")
        assert "dead-job" in dead_set
        assert "dead-job" not in running_set

        items = await get_dead_letter_jobs()
        assert len(items) == 1
        assert items[0]["job_id"] == "dead-job"

        await remove_from_dead("dead-job")
        assert "dead-job" not in dead_set


@pytest.mark.asyncio
async def test_publish_job_event_uses_pubsub(mock_redis):
    redis_mock, *_, published = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import publish_job_event, JOB_EVENTS_CHANNEL
        await publish_job_event({"event": "status_update", "job_id": "j1", "status": "RUNNING"})
        assert len(published) == 1
        channel, msg = published[0]
        assert channel == JOB_EVENTS_CHANNEL
        assert json.loads(msg)["job_id"] == "j1"


@pytest.mark.asyncio
async def test_idempotency_store_and_lookup(mock_redis):
    redis_mock, *_ = mock_redis
    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import check_idempotency, set_idempotency
        assert await check_idempotency("u1", "req-123") is None
        await set_idempotency("u1", "req-123", "job-999")
        assert await check_idempotency("u1", "req-123") == "job-999"


@pytest.mark.asyncio
async def test_get_queue_stats(mock_redis):
    redis_mock, sorted_set, running_set, *_ = mock_redis
    sorted_set["j1"] = 9e12
    sorted_set["j2"] = 8e12
    running_set.add("j3")

    with patch("app.services.queue_service.get_redis", return_value=redis_mock):
        from app.services.queue_service import get_queue_stats
        stats = await get_queue_stats()
        assert stats["pending"] == 2
        assert stats["running"] == 1
        assert stats["dead"] == 0
