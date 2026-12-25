# HTTP and live updates

The local API exposes OpenAPI at http://127.0.0.1:8000/openapi.json and Swagger at /docs when run directly. The web proxy only needs /api/. Keep cookies across calls and send X-Vuta with value 1 on every mutation. Browser Origin must match ORIGIN.

| Method and path under /api/v1 | Result |
| --- | --- |
| GET /health, /ready, /platforms | Liveness, database/Redis/storage readiness and enabled sources |
| POST /media/inspect | Send {"url":"https://media.example/clip.mp4","authorized":true} to obtain a ticket (202) |
| GET /media/inspect/{ticket} | Poll until options is an array. Tickets expire after ten minutes. |
| POST /downloads | Send {"ticket":"…","choice":0,"slots":3,"retries":3}. Choice is zero-based. |
| GET /downloads | Optional status, order (asc or desc), offset and limit (1–500) |
| GET or DELETE /downloads/{id} | Read or remove your job. A busy file returns 409. |
| POST /downloads/{id}/{action} | pause, resume, cancel or retry. Retry starts over. |
| POST /downloads/bulk/{action} | pause or resume the server queue |
| GET /downloads/{id}/file | Private attachment when READY. Single Range, If-Range, ETag and Accept-Ranges supported. |
| WS /ws/downloads | Session snapshot on connect, changes at most once per second and a 15-second heartbeat |

Missing ownership returns 404. An unavailable file returns 410. Invalid ranges return 416. A stale If-Range can return the entire file with 200. Never append that response to a partial file. Rate limits return 429. Storage admission can return 507. Errors include detail. Job errors are in error. Treat absent totals, speeds and ETAs as unknown.
