FROM python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* && useradd -u 10001 -m vuta && mkdir /data && chown vuta /data
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=vuta . .
USER vuta
ENV PYTHONDONTWRITEBYTECODE=1 STORAGE=/data/media
CMD ["uvicorn","app.api.main:app","--host","0.0.0.0","--no-access-log"]
