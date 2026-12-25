from typing import Literal

from pydantic import UUID4, BaseModel, Field


class Inspect(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    authorized: Literal[True]


class Start(BaseModel):
    ticket: UUID4
    choice: int = Field(ge=0, le=200)
    slots: int = Field(default=3, ge=1, le=3)
    retries: int = Field(default=3, ge=0, le=5)
