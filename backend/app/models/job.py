import time
from uuid import uuid4

from sqlalchemy import JSON, BigInteger, Column, Float, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "downloads"
    id = Column(String, primary_key=True, default=lambda: str(uuid4()))
    owner = Column(String, index=True, nullable=False)
    source = Column(String, nullable=False)
    media = Column(JSON, nullable=False)
    status = Column(String, index=True, default="QUEUED")
    created = Column(Float, default=time.time)
    updated = Column(Float, default=time.time, onupdate=time.time)
    due = Column(Float, default=0)
    attempts = Column(Integer, default=0)
    retries = Column(Integer, default=3)
    slots = Column(Integer, default=3)
    size = Column(BigInteger().with_variant(Integer, "sqlite"))
    done = Column(BigInteger().with_variant(Integer, "sqlite"), default=0)
    speed = Column(Float)
    validator = Column(String)
    error = Column(String)

    def public(self):
        running = self.status == "DOWNLOADING"
        return dict(
            id=self.id,
            download_id=self.id,
            **self.media,
            created=self.created,
            status=self.status,
            stage="server_processing"
            if self.status == "PROCESSING"
            else "server_retrieval",
            total_bytes=self.size,
            downloaded_bytes=self.done,
            progress=round(self.done * 100 / self.size, 2) if self.size else None,
            speed_bytes_per_second=self.speed if running else None,
            eta_seconds=round((self.size - self.done) / self.speed)
            if running and self.size and self.speed
            else None,
            resumable=bool(self.validator),
            error=self.error,
        )


class Chunk(Base):
    """Only durable, fully received ranges have rows."""

    __tablename__ = "download_chunks"
    job_id = Column(
        String, ForeignKey("downloads.id", ondelete="CASCADE"), primary_key=True
    )
    track = Column(String(8), primary_key=True)
    start = Column(BigInteger, primary_key=True)
    length = Column(Integer, nullable=False)
    total = Column(BigInteger, nullable=False)
    identity = Column(String(64), nullable=False)
    validator = Column(String, nullable=True)
    checksum = Column(String(64), nullable=False)
