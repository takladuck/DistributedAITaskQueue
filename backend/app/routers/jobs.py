import uuid
import math
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from sqlalchemy.orm import selectinload
from app.database import get_db
from app.models.job import Job, JobStatus
from app.models.task import Task
from app.models.user import User
from app.schemas.job import JobSubmit, JobResponse, JobListResponse, DeadLetterResponse
from app.services.auth_service import get_current_user
from app.services import queue_service
from app.services.ws_manager import manager
from app.services.webhook_service import validate_webhook_url

router = APIRouter(prefix="/jobs", tags=["jobs"])
PER_PAGE = 20


def _get_token(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    return auth[7:] if auth.startswith("Bearer ") else ""


def _to_job_response(job: Job) -> JobResponse:
    """Serialize Job ORM object including task metadata when loaded."""
    data = JobResponse.model_validate(job)
    task = getattr(job, "task", None)
    if task is not None:
        data.task_name = task.name
        data.task_type = task.task_type.value if hasattr(task.task_type, "value") else str(task.task_type)
    return data


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def submit_job(
    payload: JobSubmit,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)

    # Idempotency check: prevent duplicate job submission on network retries
    clean_idem_key = idempotency_key.strip() if idempotency_key else None
    if clean_idem_key:
        existing_job_id = await queue_service.check_idempotency(str(user.id), clean_idem_key)
        if existing_job_id:
            try:
                existing_res = await db.execute(
                    select(Job)
                    .options(selectinload(Job.task))
                    .where(and_(Job.id == uuid.UUID(existing_job_id), Job.user_id == user.id))
                )
                existing_job = existing_res.scalar_one_or_none()
                if existing_job:
                    return _to_job_response(existing_job)
            except ValueError:
                pass

    # Validate optional webhook callback URL (SSRF protection)
    validated_webhook = None
    if payload.webhook_url:
        try:
            validated_webhook = validate_webhook_url(payload.webhook_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    # Verify task belongs to user
    task_result = await db.execute(
        select(Task).where(and_(Task.id == payload.task_id, Task.user_id == user.id, Task.is_deleted == False))
    )
    task = task_result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    job = Job(
        id=uuid.uuid4(),
        task_id=task.id,
        user_id=user.id,
        status=JobStatus.QUEUED,
        priority=payload.priority,
        webhook_url=validated_webhook,
        queued_at=datetime.now(timezone.utc),
    )
    db.add(job)
    await db.commit()
    await queue_service.enqueue(str(job.id), payload.priority)

    if clean_idem_key:
        await queue_service.set_idempotency(str(user.id), clean_idem_key, str(job.id))

    event = manager._make_update(
        str(job.id),
        "QUEUED",
        progress=0,
        user_id=str(user.id),
        task_type=task.task_type.value,
    )
    await queue_service.publish_job_event(event)

    resp = JobResponse.model_validate(job)
    resp.task_name = task.name
    resp.task_type = task.task_type.value
    return resp


@router.get("/dead-letter", response_model=DeadLetterResponse)
async def list_dead_letter_jobs(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Inspect permanently failed jobs currently tracked in the Redis Dead Letter Queue."""
    token = _get_token(request)
    user: User = await get_current_user(token, db)

    dlq_entries = await queue_service.get_dead_letter_jobs(limit=50)
    dlq_ids = []
    for entry in dlq_entries:
        try:
            dlq_ids.append(uuid.UUID(entry["job_id"]))
        except ValueError:
            continue

    if not dlq_ids:
        return DeadLetterResponse(items=[], total=0)

    result = await db.execute(
        select(Job)
        .options(selectinload(Job.task))
        .where(and_(Job.id.in_(dlq_ids), Job.user_id == user.id))
        .order_by(Job.completed_at.desc())
    )
    jobs = result.scalars().all()
    items = [_to_job_response(j) for j in jobs]
    return DeadLetterResponse(items=items, total=len(items))


@router.get("", response_model=JobListResponse)
async def list_jobs(
    request: Request,
    page: int = 1,
    status_filter: str | None = Query(None, alias="status"),
    sort_by: str = Query("created_at", pattern="^(created_at|priority|execution_time_ms)$"),
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)

    filters = [Job.user_id == user.id]
    if status_filter:
        try:
            filters.append(Job.status == JobStatus(status_filter.upper()))
        except ValueError:
            pass

    count_q = await db.execute(select(func.count()).where(and_(*filters)))
    total = count_q.scalar_one()

    sort_col = getattr(Job, sort_by, Job.created_at)
    offset = max(0, (page - 1) * PER_PAGE)
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.task))
        .where(and_(*filters))
        .order_by(sort_col.desc())
        .offset(offset)
        .limit(PER_PAGE)
    )
    jobs = result.scalars().all()
    return JobListResponse(
        items=[_to_job_response(j) for j in jobs],
        total=total,
        page=page,
        per_page=PER_PAGE,
        total_pages=math.ceil(total / PER_PAGE) if total else 1,
    )


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.task))
        .where(and_(Job.id == job_id, Job.user_id == user.id))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _to_job_response(job)


@router.post("/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.task))
        .where(and_(Job.id == job_id, Job.user_id == user.id))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in (JobStatus.PENDING, JobStatus.QUEUED):
        raise HTTPException(status_code=400, detail="Only PENDING or QUEUED jobs can be cancelled")
    await queue_service.cancel_job(str(job.id))
    job.status = JobStatus.CANCELLED
    job.completed_at = datetime.now(timezone.utc)
    db.add(job)
    await db.flush()
    await db.refresh(job)

    event = manager._make_update(
        str(job.id),
        "CANCELLED",
        user_id=str(user.id),
        task_type=job.task.task_type.value if job.task else None,
    )
    await queue_service.publish_job_event(event)
    return _to_job_response(job)


@router.post("/{job_id}/retry", response_model=JobResponse)
async def retry_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.task))
        .where(and_(Job.id == job_id, Job.user_id == user.id))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
        raise HTTPException(status_code=400, detail="Only FAILED or CANCELLED jobs can be retried")

    await queue_service.remove_from_dead(str(job.id))
    job.retry_count = 0
    job.status = JobStatus.QUEUED
    job.error_message = None
    job.result = None
    job.queued_at = datetime.now(timezone.utc)
    job.started_at = None
    job.completed_at = None
    job.execution_time_ms = None
    db.add(job)
    await db.commit()
    await queue_service.enqueue(str(job.id), job.priority)

    event = manager._make_update(
        str(job.id),
        "QUEUED",
        user_id=str(user.id),
        task_type=job.task.task_type.value if job.task else None,
    )
    await queue_service.publish_job_event(event)
    return _to_job_response(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    token = _get_token(request)
    user: User = await get_current_user(token, db)
    result = await db.execute(
        select(Job).where(and_(Job.id == job_id, Job.user_id == user.id))
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    await queue_service.cancel_job(str(job.id))
    await db.delete(job)
