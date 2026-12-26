# Download lifecycle

Inspection precedes creating a job. Start moves directly to QUEUED. A worker takes a nonblocking per-job file lock, checks session capacity under a second lock, then conditionally changes QUEUED to DOWNLOADING. The job enters PROCESSING for local validation or conversion and READY when the private file exists. No server state implies device delivery.

Pause moves queued work directly to PAUSED. Active work changes to PAUSING until the worker observes it. Progress hooks run between blocks and FFmpeg is polled during conversion. Slow upstream requests can delay acknowledgements. Keep the original input for conversion retries. Cancellation makes work ineligible for publication. Repeat controls do not duplicate work. A resume issued before PAUSED is acknowledged has no effect.

For new tracks with a known size of at least 2 MiB, the worker requests 2 MiB ranges. It checks each 206 response and its Content-Range. A stable HTTP validator or a matching YouTube media ID, format, size and Google video revision (lmt) identifies the representation. The worker syncs bytes to a private staging file before recording each SHA-256 checksum in the database. Resume checks saved ranges locally and fetches missing or damaged chunks. A changed representation requires an explicit restart.

Each transfer starts with one request, increases concurrency after successful reads and halves it on transient errors. Failed chunks retry independently. For provider links returning 403 or 410 the worker refreshes metadata once per track per attempt and checks the representation before continuing. The worker promotes complete tracks atomically before processing.

Existing partial files and unsupported sources use the streaming path. Without a usable HTTP validator or range support, the worker compares every saved byte against a fresh response before appending. This verification uses bandwidth and has its own percentage. A mismatch preserves the existing partial file. Transient network failures schedule exponential delays with jitter, using delayed Celery messages with Beat recovery. Permanent errors require user action. Beat requeues abandoned active rows only when their lock is free. Retention changes dormant entries to EXPIRED before removing files. A shared delivery lock excludes cleanup.

Device TRANSFERRING, PAUSED and COMPLETED are independent. Web Locks serialize saves across tabs. AbortController stops the fetch. A dedicated worker writes directly to an OPFS access handle, flushing every 4 MiB, on pause and at completion. Browsers without access handles use a writable stream with progressively larger checkpoints. After an abrupt exit the browser may need to repeat uncommitted bytes. The physical file length overrides the last displayed offset. Resume checks the saved validator and range response. Completion means an origin-private copy exists. The browser controls the final export.

## Separate tracks
YouTube video-only tracks are offered when a compatible authorized audio track fits the size budget. The two format IDs are saved together. A completed first track survives pause and worker recovery. Only the current track uses the partial file and validator. The worker combines the local streams using explicit FFmpeg maps and stream copy. The manager reports aggregate input progress until READY, when it switches to the measured output size. Cancellation and expiry clean up both tracks.

## Automatic resume

Settings → Retry interruptions enables up to three retries by default. Retry limit controls the number. Server jobs use the settings saved when they were queued. After a temporary failure the worker can retry a range inline, then schedule a fresh attempt using the saved progress. Pausing or cancelling a queued job prevents the scheduled task from continuing it.

While Vuta stays open, supported device saves retry network errors, temporary HTTP failures and incomplete transfers from the committed file length. The browser waits for connectivity and respects Wi-Fi only. Pause save stops a pending retry. After a page reload, a manual pause or an exhausted retry limit, use Resume save. Downloads handled entirely by the browser follow its own retry behavior. A source mismatch or storage problem requires user action.
