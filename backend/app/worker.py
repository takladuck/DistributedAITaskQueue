"""
Standalone worker process.
Run with: python -m app.worker
Polls Redis priority queue with bounded concurrency, executes AI tasks,
publishes cross-process WebSocket events via Redis Pub/Sub, delivers signed webhooks,
and recovers stale jobs after worker crashes.
"""
import asyncio
import logging
import os
import signal
import uuid
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, and_
from app.config import settings
from app.database import async_session_factory
from app.models.job import Job, JobStatus
from app.models.task import Task
from app.services import queue_service, ai_service, webhook_service
from app.services.ws_manager import manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s [WORKER] %(message)s")
log = logging.getLogger(__name__)

WORKER_ID = os.environ.get("WORKER_ID", str(uuid.uuid4())[:8])


async def _update_job(job_id_str: str, **kwargs):
    """Update job fields in the database."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Job).where(Job.id == uuid.UUID(job_id_str))
        )
        job = result.scalar_one_or_none()
        if not job:
            return None
        for k, v in kwargs.items():
            setattr(job, k, v)
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job


async def _get_job_with_task(job_id_str: str):
    """Fetch job and its associated task from DB."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Job).where(Job.id == uuid.UUID(job_id_str))
        )
        job = result.scalar_one_or_none()
        if not job:
            return None, None
        task_result = await session.execute(
            select(Task).where(Task.id == job.task_id)
        )
        task = task_result.scalar_one_or_none()
        return job, task


async def _publish_status(
    job_id: str,
    status: str,
    progress: int = 0,
    result=None,
    error: str | None = None,
    user_id: str | None = None,
    task_type: str | None = None,
):
    await queue_service.update_job_status(job_id, status, progress)
    event = manager._make_update(
        job_id,
        status,
        progress=progress,
        result=result,
        error=error,
        user_id=user_id,
        task_type=task_type,
    )
    await queue_service.publish_job_event(event)


async def process_job(job_id: str, semaphore: asyncio.Semaphore | None = None):
    """Process a single job: execute AI task, update DB, notify WS & optional webhook."""
    async def _run():
        job, task = await _get_job_with_task(job_id)
        if not job or not task:
            log.warning(f"Job or task not found: {job_id}")
            await queue_service.release_lock(job_id)
            return

        retry_requeued = False
        user_id_str = str(job.user_id)
        task_type_str = task.task_type.value if hasattr(task.task_type, "value") else str(task.task_type)
        start_time = datetime.now(timezone.utc)

        await _update_job(
            job_id,
            status=JobStatus.RUNNING,
            started_at=start_time,
        )
        await _publish_status(
            job_id, "RUNNING", progress=10, user_id=user_id_str, task_type=task_type_str
        )
        log.info(f"[{WORKER_ID}] Processing job {job_id} | type={task_type_str} | priority={job.priority}")

        try:
            await _publish_status(
                job_id, "RUNNING", progress=30, user_id=user_id_str, task_type=task_type_str
            )

            result = await ai_service.execute(task.task_type, task.payload)

            end_time = datetime.now(timezone.utc)
            exec_ms = int((end_time - start_time).total_seconds() * 1000)

            await _update_job(
                job_id,
                status=JobStatus.COMPLETED,
                result=result,
                completed_at=end_time,
                execution_time_ms=exec_ms,
                error_message=None,
            )
            await _publish_status(
                job_id,
                "COMPLETED",
                progress=100,
                result=result,
                user_id=user_id_str,
                task_type=task_type_str,
            )
            log.info(f"[{WORKER_ID}] Job {job_id} completed in {exec_ms}ms")

            if job.webhook_url:
                await webhook_service.send_webhook(
                    job.webhook_url,
                    {
                        "event": "job.completed",
                        "job_id": job_id,
                        "task_type": task_type_str,
                        "status": "COMPLETED",
                        "execution_time_ms": exec_ms,
                        "result": result,
                        "completed_at": end_time.isoformat(),
                    },
                )

        except Exception as exc:
            log.error(f"[{WORKER_ID}] Job {job_id} failed: {exc}")

            async with async_session_factory() as session:
                r = await session.execute(select(Job).where(Job.id == uuid.UUID(job_id)))
                fresh_job = r.scalar_one_or_none()
                retry_count = (fresh_job.retry_count if fresh_job else 0) + 1
                max_retries = fresh_job.max_retries if fresh_job else 3

            if retry_count >= max_retries:
                failed_at = datetime.now(timezone.utc)
                await queue_service.move_to_dead(job_id)
                await _update_job(
                    job_id,
                    status=JobStatus.FAILED,
                    error_message=str(exc),
                    retry_count=retry_count,
                    completed_at=failed_at,
                )
                await _publish_status(
                    job_id,
                    "FAILED",
                    progress=0,
                    error=str(exc),
                    user_id=user_id_str,
                    task_type=task_type_str,
                )
                log.warning(f"[{WORKER_ID}] Job {job_id} moved to dead letter queue after {retry_count} retries")

                if job.webhook_url:
                    await webhook_service.send_webhook(
                        job.webhook_url,
                        {
                            "event": "job.failed",
                            "job_id": job_id,
                            "task_type": task_type_str,
                            "status": "FAILED",
                            "error": str(exc),
                            "failed_at": failed_at.isoformat(),
                        },
                    )
            else:
                await _update_job(
                    job_id,
                    status=JobStatus.QUEUED,
                    error_message=str(exc),
                    retry_count=retry_count,
                )
                await _publish_status(
                    job_id,
                    "QUEUED",
                    progress=0,
                    error=f"Retrying ({retry_count}/{max_retries})",
                    user_id=user_id_str,
                    task_type=task_type_str,
                )
                await queue_service.release_and_requeue(job_id, job.priority)
                retry_requeued = True
                log.info(f"[{WORKER_ID}] Job {job_id} re-queued for retry {retry_count}/{max_retries}")

        finally:
            if not retry_requeued:
                await queue_service.release_lock(job_id)

    if semaphore is None:
        await _run()
    else:
        async with semaphore:
            await _run()


async def reap_stale_jobs():
    """Recover jobs stuck in RUNNING whose Redis lock expired (e.g., worker crash or sleep)."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.STALE_JOB_TIMEOUT_SECONDS)
    async with async_session_factory() as session:
        res = await session.execute(
            select(Job).where(
                and_(
                    Job.status == JobStatus.RUNNING,
                    Job.started_at.isnot(None),
                    Job.started_at < cutoff,
                )
            )
        )
        stale_jobs = res.scalars().all()

    recovered = 0
    for job in stale_jobs:
        job_id_str = str(job.id)
        if await queue_service.is_job_locked(job_id_str):
            continue

        next_retry = job.retry_count + 1
        if next_retry >= job.max_retries:
            await queue_service.move_to_dead(job_id_str)
            await _update_job(
                job_id_str,
                status=JobStatus.FAILED,
                retry_count=next_retry,
                error_message="Worker heartbeat/lock expired before completion",
                completed_at=datetime.now(timezone.utc),
            )
            await _publish_status(
                job_id_str,
                "FAILED",
                progress=0,
                error="Worker lock expired before completion",
                user_id=str(job.user_id),
            )
        else:
            await _update_job(
                job_id_str,
                status=JobStatus.QUEUED,
                retry_count=next_retry,
                error_message="Recovered from stale RUNNING state",
            )
            await queue_service.enqueue(job_id_str, job.priority)
            await _publish_status(
                job_id_str,
                "QUEUED",
                progress=0,
                error=f"Recovered stale job ({next_retry}/{job.max_retries})",
                user_id=str(job.user_id),
            )
        recovered += 1
        log.warning(f"[{WORKER_ID}] Reaped stale job {job_id_str}")
    return recovered


async def stale_reaper_loop(shutdown_event: asyncio.Event):
    """Periodically scan for orphaned RUNNING jobs."""
    while not shutdown_event.is_set():
        try:
            await reap_stale_jobs()
        except Exception as exc:
            log.error(f"Stale job reaper error: {exc}")
        try:
            await asyncio.wait_for(shutdown_event.wait(), timeout=60.0)
        except asyncio.TimeoutError:
            pass


async def heartbeat_loop(shutdown_event: asyncio.Event):
    """Write worker heartbeat to Redis every 10s."""
    while not shutdown_event.is_set():
        try:
            await queue_service.set_worker_heartbeat(WORKER_ID)
        except Exception as exc:
            log.warning(f"Heartbeat write failed: {exc}")
        try:
            await asyncio.wait_for(shutdown_event.wait(), timeout=10.0)
        except asyncio.TimeoutError:
            pass


async def worker_loop(shutdown_event: asyncio.Event):
    """Main bounded-concurrency worker polling loop with graceful drain on shutdown."""
    log.info(f"Worker {WORKER_ID} started (max_concurrent={settings.MAX_CONCURRENT_JOBS})")
    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_JOBS)
    in_flight: set[asyncio.Task] = set()

    while not shutdown_event.is_set():
        try:
            # Apply backpressure: only dequeue when concurrency slot is free
            if len(in_flight) >= settings.MAX_CONCURRENT_JOBS:
                await asyncio.sleep(0.2)
                continue

            job_id = await queue_service.dequeue()
            if not job_id:
                await asyncio.sleep(0.5)
                continue

            if not await queue_service.acquire_lock(job_id):
                log.debug(f"Job {job_id} already locked, skipping")
                continue

            task = asyncio.create_task(process_job(job_id, semaphore))
            in_flight.add(task)
            task.add_done_callback(in_flight.discard)
            await asyncio.sleep(0.05)

        except Exception as exc:
            log.error(f"Worker loop error: {exc}")
            await asyncio.sleep(1)

    if in_flight:
        log.info(f"Worker {WORKER_ID} draining {len(in_flight)} in-flight jobs...")
        await asyncio.gather(*in_flight, return_exceptions=True)
    log.info(f"Worker {WORKER_ID} stopped cleanly")


async def main():
    shutdown_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shutdown_event.set)
        except NotImplementedError:
            # Windows event loops do not support add_signal_handler
            pass

    try:
        await asyncio.gather(
            worker_loop(shutdown_event),
            heartbeat_loop(shutdown_event),
            stale_reaper_loop(shutdown_event),
        )
    finally:
        await queue_service.close_redis()


if __name__ == "__main__":
    asyncio.run(main())
