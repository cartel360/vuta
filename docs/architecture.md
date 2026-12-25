# Components

The browser sends same-origin JSON requests via Vite in development and Nginx in production. API workers authenticate a Redis-backed cookie. Inspections use a short-lived Redis ticket. Download jobs are durable SQL rows. Celery messages carry IDs. Celery Beat reconciles jobs every 30 seconds. API and worker processes share the same private filesystem and lock namespace.

An API process sends session-filtered snapshots over a WebSocket. React Query owns the live response. Dexie persists metadata and separate device save records. Zustand persists preferences. Media stays outside the service worker cache.

## Provider integration

Start in backend/app/providers/media.py. Add exact platform roots to domains and opt in with PLATFORMS. Restrict the yt-dlp extractor list and include only explicitly permitted sources. For a new adapter implement inspect(url) returning pairs of public format metadata and private transport details. resolve(job) must extract again and verify the selected identity. Keep signed URLs, headers and cookies out of public metadata. Normalize failures to Problem or Temporary and reject unknown DRM status where required by the provider.

Add a recognizable indicator to Home, a controlled fixture for valid and restricted responses and tests for deceptive hostnames, redirects, unavailable formats and stale validators. Keep the adapter disabled until permissions and egress rules have been reviewed.
