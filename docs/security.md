# Security review

Vuta processes untrusted URLs and files. Treat the service as privileged infrastructure and restrict deployment to trusted users until your operational review is complete.

## Boundaries

- Source selection is opt-in. Require user permission and permission from the host platform. Visibility is insufficient. Operators must determine which sources and uses are permissible. Vuta has no entitlement service. It provides no cookie import, credential forwarding or DRM decryption.
- The API accepts HTTPS on 443 with a limited hostname grammar. Direct source matching is exact. Extraction uses a limited list of yt-dlp extractors. Direct redirects are limited, revalidated and never forward authorization headers. Outbound destinations can include public CDN hosts.
- Compose workers only join the internal Docker network. Their CONNECT gateway resolves all addresses, rejects non-public destinations and opens the socket to the checked numeric address. Local prefork workers guard DNS results at connection time. Local execution lacks network isolation. Block private, link-local, metadata and management addresses in host egress policy too. Never publish the gateway, Redis or database ports.
- Keep the application behind TLS. The random 256-bit session cookie is HttpOnly and SameSite Strict. SQL stores a derived identifier. Redis holds session secrets and inspection tickets and must be protected. Origin and a custom mutation header defend against browser cross-site requests. WebSockets require the matching origin. The internal backend trusts its forwarding proxy. Do not make it directly internet-accessible.
- The queue contains original source URLs for retries. These may include sensitive query parameters. Protect the database, Redis persistence, backups and storage volume. Do not enable SQL echo, request body logging, access logs containing share parameters or Celery argument logging. No source URL belongs in a public snapshot.
- User-controlled titles are display data. The server generates UUID paths and download names. Local probing and conversion use argument arrays, file-only protocols, format restrictions, deadlines and size checks. The worker account can access other jobs on the same volume. A separate per-job sandbox would reduce this risk.
- Rate counters, per-session slots, worker concurrency, storage admission and task deadlines bound typical use. Storage checks are advisory under concurrency. Metadata responses and extractor memory use need monitoring. Enforce volume quotas, aggregate traffic shaping, connection limits and request size limits at the edge.

## Before launch

Exercise controlled URLs against the deployed gateway and inspect network rules. Audit dependency locks and rebuild base images. Review provider terms, set retention for the deployment and update the privacy page if it differs. Verify no other origin is served under Vuta's storage scope. Confirm anonymous-session expiry and cleanup after a full retention cycle. Test restores without leaking prior session data.
