"""Run against an isolated PostgreSQL database and Redis instance with no other workers."""
import asyncio
import uuid
from unittest.mock import AsyncMock, patch

import httpx

from app.main import app
from app.services import queue_service
from app.worker import process_job


async def check():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            registration = await client.post("/auth/register", json={
                "email": f"smoke-{uuid.uuid4().hex}@example.com", "password": uuid.uuid4().hex,
            })
            registration.raise_for_status()
            client.headers["Authorization"] = "Bearer " + registration.json()["access_token"]
            task = await client.post("/tasks", json={
                "name": "Context profile", "task_type": "INPUT_PROFILE", "payload": {"text": "hello\nhello"},
            })
            task.raise_for_status()
            job = await client.post("/jobs", json={"task_id": task.json()["id"]})
            job.raise_for_status()
            job_id = job.json()["id"]
            assert await queue_service.dequeue() == job_id
            assert await queue_service.acquire_lock(job_id)
            with patch("app.worker.ai_service.execute", new_callable=AsyncMock, side_effect=RuntimeError("Temporary failure")):
                await process_job(job_id)
            assert await queue_service.dequeue() == job_id
            assert await queue_service.acquire_lock(job_id)
            await process_job(job_id)
            detail = await client.get(f"/jobs/{job_id}")
            detail.raise_for_status()
            assert detail.json()["retry_count"] == 1
            assert detail.json()["status"] == "COMPLETED"
            assert detail.json()["result"]["duplicate_lines"] == 1
            print("Verified registration, task creation, dispatch, worker execution and stored result.")


if __name__ == "__main__":
    asyncio.run(check())
