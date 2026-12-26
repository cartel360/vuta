from sqlalchemy import select, update

from app.core.config import Session
from app.models.job import Job

active = ("DOWNLOADING", "PROCESSING", "PAUSING")
rules = {
    "pause": {"QUEUED": "PAUSED", "DOWNLOADING": "PAUSING", "PROCESSING": "PAUSING"},
    "resume": {"PAUSED": "QUEUED"},
    "retry": {"FAILED": "QUEUED", "EXPIRED": "QUEUED", "CANCELLED": "QUEUED"},
    "cancel": dict.fromkeys((*active, "QUEUED", "PAUSED", "FAILED"), "CANCELLED"),
}


def change(key, states, target, **values):
    with Session.begin() as db:
        return db.execute(
            update(Job)
            .where(Job.id == key, Job.status.in_(states))
            .values(status=target, **values)
        ).rowcount


recoverable = {
    "No continuation validator. Retry to restart from zero.",
    "Network interrupted. Retry to restart.",
    "Network interrupted. Resume to continue.",
}


def control(job, action):
    target = rules[action].get(job.status)
    if (
        action == "resume"
        and job.status == "FAILED"
        and (
            job.error in recoverable
            or (job.done and "Retry to restart" not in (job.error or ""))
        )
    ):
        target = "QUEUED"
    if target:
        extra = {"error": None, "attempts": 0, "due": 0} if target == "QUEUED" else {}
        if action == "retry":
            extra.update(done=0, validator=None)
        return change(job.id, [job.status], target, **extra)


def listing(owner):
    with Session() as db:
        return [
            j.public()
            for j in db.scalars(
                select(Job).where(Job.owner == owner).order_by(Job.created.desc())
            )
        ]
