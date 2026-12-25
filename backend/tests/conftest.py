import os
import tempfile

folder = tempfile.TemporaryDirectory()
os.environ.update(
    MAX_BYTES="0",
    STORAGE=folder.name,
    DATABASE_URL="sqlite:///" + folder.name + "/test.db",
    DIRECT_HOSTS="media.example",
    PLATFORMS="YouTube,TikTok,X",
    REDIS_URL=os.getenv("TEST_REDIS", "redis://127.0.0.1:16389/14"),
    ORIGIN="http://localhost:5173",
)
