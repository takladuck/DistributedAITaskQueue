import asyncio
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select, and_
from app.database import async_session_factory
from app.models.job import Job
from app.services.auth_service import decode_token
from app.services.ws_manager import manager
from app.services import queue_service

router = APIRouter(tags=["websocket"])


def _authenticate_ws(token: str | None) -> str | None:
    """Validate access JWT from WebSocket query parameter."""
    if not token:
        return None
    return decode_token(token, "access")


@router.websocket("/ws/jobs/{job_id}")
async def ws_job(
    websocket: WebSocket,
    job_id: str,
    token: str | None = Query(default=None),
):
    user_id = _authenticate_ws(token)
    if not user_id:
        await websocket.close(code=4401, reason="Unauthorized")
        return

    # Verify job ownership before streaming updates
    try:
        job_uuid = uuid.UUID(job_id)
        user_uuid = uuid.UUID(user_id)
    except ValueError:
        await websocket.close(code=4400, reason="Invalid ID format")
        return

    async with async_session_factory() as session:
        res = await session.execute(
            select(Job).where(and_(Job.id == job_uuid, Job.user_id == user_uuid))
        )
        job = res.scalar_one_or_none()

    if not job:
        await websocket.close(code=4404, reason="Job not found")
        return

    await manager.connect_job(job_id, websocket)
    try:
        # Send immediate snapshot from Redis (or DB fallback)
        redis_status = await queue_service.get_job_redis_status(job_id)
        if redis_status:
            await websocket.send_json({
                "event": "status_update",
                "job_id": job_id,
                "status": redis_status.get("status", job.status.value),
                "progress": int(redis_status.get("progress", 0)),
                "result": job.result,
                "error": job.error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
        else:
            await websocket.send_json({
                "event": "status_update",
                "job_id": job_id,
                "status": job.status.value,
                "progress": 100 if job.status.value == "COMPLETED" else 0,
                "result": job.result,
                "error": job.error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect_job(job_id, websocket)
    except Exception:
        manager.disconnect_job(job_id, websocket)


@router.websocket("/ws/dashboard")
async def ws_dashboard(
    websocket: WebSocket,
    token: str | None = Query(default=None),
):
    user_id = _authenticate_ws(token)
    if not user_id:
        await websocket.close(code=4401, reason="Unauthorized")
        return

    await manager.connect_dashboard(websocket, user_id=user_id)
    try:
        while True:
            stats = await queue_service.get_queue_stats()
            workers = await queue_service.get_active_workers()
            await websocket.send_json({
                "event": "dashboard_update",
                "queue_stats": stats,
                "active_workers": len(workers),
                "worker_ids": workers,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
            try:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
                if data == "ping":
                    await websocket.send_text("pong")
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        manager.disconnect_dashboard(websocket)
    except Exception:
        manager.disconnect_dashboard(websocket)
