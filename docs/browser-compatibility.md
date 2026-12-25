# Browser behavior

Install from a secure context using the install action if offered. Browsers with a manual Add to Home Screen command may require that instead. Share Target registration depends on browser and operating system support. Shared links populate the input and never auto-start a job.

| Available feature | Behavior |
| --- | --- |
| Service worker and Cache Storage | Built application shell works offline after initial installation. API and media requests are excluded. Accept an offered update to reload. |
| IndexedDB | Dexie stores recent server snapshots, device offsets and validators. Offline history reflects the last snapshot. |
| OPFS, createWritable and Web Locks | Managed saves, pause, resume and export. Directory or quota errors offer a native download fallback. |
| No managed storage | The browser takes over with its native download manager. Vuta cannot confirm delivery or pause it. |
| Clipboard read denied | Paste directly into the text field. |
| Network type absent | Wi-Fi-only cannot be enforced. The setting applies to managed device transfers where detectable. Server work is independent. |
| Notifications | Optional ready alerts while the installed service worker and an observing page are available. No push service is configured. |

Keep the app open during a device save. Mobile operating systems may suspend tabs. After reopening, resume the partial copy before server expiry. Clearing site data, browser eviction or losing the anonymous cookie can strand files. Use Export copy to keep media outside browser storage. A local copy and exported copy can consume twice the media size, with additional temporary writer space. Unavailable IndexedDB can prevent queue persistence.

The automated browser suite uses Chrome or Chromium. Verify iOS, Android install flows and Safari/Firefox fallback behavior on actual devices before rollout.
