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


def control(job, action):
    target = rules[action].get(job.status)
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
