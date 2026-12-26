import os
from pathlib import Path

from celery import Celery
from dotenv import load_dotenv
from redis import Redis
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
env = os.getenv
root = Path(env("STORAGE", "storage")).resolve()
root.mkdir(mode=0o700, exist_ok=True)
limit = int(env("MAX_BYTES", "0")) or None
if limit is not None and limit < 0:
    raise ValueError("MAX_BYTES must be zero (unlimited) or positive")
broker = env("REDIS_URL", "redis://localhost:6379/0")
cache = Redis.from_url(broker, socket_connect_timeout=2, socket_timeout=3)
queue = Celery("vuta", broker=broker, include=["app.workers.jobs"])
queue.conf.update(
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    task_time_limit=int(env("TASK_TIMEOUT", "21600")),
    beat_schedule={"recover": {"task": "maintain", "schedule": 30.0}},
)
engine = create_engine(env("DATABASE_URL", "sqlite:///vuta.db"), pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)
