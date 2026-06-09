from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.models import Job, User


def get_owned_job_or_404(
    db: Session,
    job_id: int,
    current_user: User,
) -> Job:
    job = (
        db.query(Job)
        .filter(Job.id == job_id, Job.user_id == current_user.id)
        .first()
    )

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    return job
