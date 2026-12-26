from sqlalchemy import delete, func, select

from app.core.config import Session, root
from app.models.job import Chunk


def records(key, track):
    with Session() as db:
        return list(
            db.scalars(select(Chunk).where(Chunk.job_id == key, Chunk.track == track))
        )


def stored(key):
    with Session() as db:
        return db.scalar(select(func.sum(Chunk.length)).where(Chunk.job_id == key)) or 0


def clear(key, track=None):
    with Session.begin() as db:
        stmt = delete(Chunk).where(Chunk.job_id == key)
        if track:
            stmt = stmt.where(Chunk.track == track)
        db.execute(stmt)
    for name in [track] if track else ["main", "video", "audio"]:
        spool(key, name).unlink(missing_ok=True)


def spool(key, track):
    return root / (key + ".chunks-" + track)
