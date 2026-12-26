from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class Format(BaseModel):
    title: str
    platform: str
    ext: Literal["mp4", "webm", "m4a", "mp3"]
    creator: str | None = None
    duration: float | None = None
    thumbnail: str | None = None
    audio_id: str | None = None
    format_id: str | None = None
    height: int | None = None
    audio: bool = False
    convert: bool = False
    size: int | None = None


class Inspection(BaseModel):
    ticket: UUID


class Preview(BaseModel):
    options: list[Format] | None = Field(
        description="Null during inspection. Select by zero-based index."
    )


class Download(Format):
    filename: str
    id: UUID
    download_id: UUID
    created: float
    status: Literal[
        "QUEUED",
        "DOWNLOADING",
        "PROCESSING",
        "PAUSING",
        "PAUSED",
        "READY",
        "FAILED",
        "CANCELLED",
        "EXPIRED",
    ]
    stage: str
    total_bytes: int | None
    downloaded_bytes: int
    progress: float | None
    speed_bytes_per_second: float | None
    eta_seconds: int | None
    resumable: bool
    error: str | None
