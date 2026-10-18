from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Engine

from overture.api.deps import current_user, engine_dep, require_admin
from overture.api.schemas import JobOut
from overture.jobs import progress, queue

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(current_user)])


@router.post("/scan", dependencies=[Depends(require_admin)], response_model=JobOut, status_code=202)
def start_scan(
    full: bool = Query(False, description="re-read every file, even unchanged ones"),
    engine: Engine = Depends(engine_dep),
) -> JobOut:
    """Queue a scan (incremental, or `full=true` to re-read everything).

    If an identical scan is already queued or running, that job is returned."""
    job, _ = queue.enqueue(engine, "scan", {"full": True} if full else {})
    return JobOut(**job)


@router.get("", response_model=list[JobOut])
def list_jobs(
    before_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    active: bool = False,
    engine: Engine = Depends(engine_dep),
) -> list[JobOut]:
    """Background jobs, newest first (`active=true` for queued and running ones)."""
    jobs = queue.list_jobs(engine, before_id=before_id, limit=limit, active_only=active)
    return [JobOut(**j) for j in jobs]


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, engine: Engine = Depends(engine_dep)) -> JobOut:
    """One job with its progress, result and error."""
    job = queue.get(engine, job_id)
    if job is None:
        raise HTTPException(404, f"job {job_id} does not exist")
    return JobOut(**job)


@router.post("/{job_id}/cancel", dependencies=[Depends(require_admin)], response_model=JobOut)
def cancel_job(job_id: int, engine: Engine = Depends(engine_dep)) -> JobOut:
    """Cancel a queued job now, or ask a running one to stop at its next progress report."""
    job = queue.cancel(engine, job_id)
    if job is None:
        raise HTTPException(404, f"job {job_id} does not exist")
    return JobOut(**job)


@router.get("/{job_id}/events")
def job_events(job_id: int, engine: Engine = Depends(engine_dep)) -> StreamingResponse:
    """Server-sent events: one `job` event per change in status or progress."""
    if queue.get(engine, job_id) is None:
        raise HTTPException(404, f"job {job_id} does not exist")
    return StreamingResponse(
        progress.events(engine, job_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
