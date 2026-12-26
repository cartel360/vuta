import { deviceWriter } from "./writer";
import Dexie, { type Table } from "dexie";
import { create } from "zustand";
import { persist } from "zustand/middleware";
export type Media = {
  title: string;
  platform: string;
  creator?: string;
  thumbnail?: string;
  duration?: number;
  ext: string;
  height?: number;
  audio: boolean;
  audio_id?: string | null;
  size?: number;
};
export type Job = Media & {
  filename?: string;
  id: string;
  status: string;
  created: number;
  total_bytes: number | null;
  downloaded_bytes: number;
  speed_bytes_per_second: number | null;
  eta_seconds: number | null;
  progress: number | null;
  error?: string;
  resumable: boolean;
};
export type Save = {
  id: string;
  state: "PAUSED" | "TRANSFERRING" | "COMPLETED";
  speed?: number;
  offset: number;
  etag: string;
  error?: string;
};
export const db = new Dexie("vuta") as Dexie & {
  jobs: Table<Job, string>;
  saves: Table<Save, string>;
};
db.version(1).stores({ jobs: "id,created", saves: "id" });
export const usePrefs = create(
  persist(
    () => ({
      theme: "System",
      quality: "Best",
      format: "MP4",
      slots: 3,
      retry: true,
      retries: 3,
      notify: false,
      wifi: false,
      language: "English",
    }),
    { name: "vuta-settings" },
  ),
);
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch("/api/v1/" + path, {
    method: body === undefined ? "GET" : body === null ? "DELETE" : "POST",
    headers: { "X-Vuta": "1", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const error = (await r.json().catch(() => ({}))).detail;
    throw Error(
      typeof error === "string"
        ? error
        : "Request failed. Check the link and try again.",
    );
  }
  return r.status === 204 ? (undefined as T) : await r.json();
}
export const fileUrl = (id: string) => "/api/v1/downloads/" + id + "/file";
export const capable = () =>
  typeof navigator.storage?.getDirectory === "function" &&
  !!navigator.locks &&
  typeof globalThis.FileSystemFileHandle?.prototype.createWritable ===
    "function";
export function exportFile(url: string, j: Job) {
  const a = document.createElement("a");
  a.href = url;
  // Older offline jobs predate the API filename field.
  const stem = j.title
    .replace(/[<>:"/\\|?*]/g, "_")
    .trim()
    .replace(/(?: - Vuta)*(?:\.(?:mp4|webm|m4a|mp3))?$/i, "");
  a.download = j.filename ?? (stem || "Media") + " - Vuta." + j.ext;
  a.click();
}
export async function openSaved(j: Job) {
  const dir = await navigator.storage.getDirectory();
  const file = await (await dir.getFileHandle(j.id)).getFile();
  const url = URL.createObjectURL(file);
  exportFile(url, j);
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
const controllers = new Map<string, AbortController>();
export function pause(id: string) {
  controllers.get(id)?.abort();
  channel?.postMessage(id);
}
const channel =
  typeof BroadcastChannel === "function" ? new BroadcastChannel("vuta") : null;
if (channel) channel.onmessage = (e) => controllers.get(e.data)?.abort();
export async function discard(id: string) {
  if (capable())
    await navigator.locks.request(id, async () => {
      await (
        await navigator.storage.getDirectory()
      )
        .removeEntry(id)
        .catch(() => {});
    });
  await db.saves.delete(id);
}
export async function recover() {
  for (const s of await db.saves.toArray())
    if (s.state === "TRANSFERRING")
      await navigator.locks.request(
        s.id,
        { ifAvailable: true },
        async (lock) => {
          if (lock) {
            const file = await (
              await navigator.storage.getDirectory()
            )
              .getFileHandle(s.id)
              .then((f) => f.getFile())
              .catch(() => null);
            await db.saves.update(s.id, {
              state: "PAUSED",
              offset: file?.size || 0,
              speed: undefined,
            });
          }
        },
      );
}
export function wifiAllowed() {
  const type = (navigator as Navigator & { connection?: { type: string } })
    .connection?.type;
  return (
    !usePrefs.getState().wifi || !type || type === "unknown" || type === "wifi"
  );
}
class NetworkInterruption extends Error {}

function waitForRetry(signal: AbortSignal, delay: number) {
  return new Promise<void>((resolve) => {
    function check() {
      if (!signal.aborted && (!navigator.onLine || !wifiAllowed())) {
        timer = setTimeout(check, 1000);
        return;
      }
      clearTimeout(timer);
      signal.removeEventListener("abort", check);
      window.removeEventListener("online", check);
      resolve();
    }
    let timer = setTimeout(check, delay);
    window.addEventListener("online", check);
    signal.addEventListener("abort", check);
    if (signal.aborted) check();
  });
}

export async function transfer(j: Job) {
  if (!wifiAllowed()) throw Error("Connect to Wi-Fi or disable Wi-Fi only.");
  const id = j.id;
  if (!capable()) return exportFile(fileUrl(id), j);
  await navigator.locks.request(id, { ifAvailable: true }, async (lock) => {
    if (!lock) return;
    const c = new AbortController();
    controllers.set(id, c);
    try {
      for (let attempt = 0; ; attempt++) {
        const request = new AbortController();
        let offset = 0,
          etag = "";
        let handle: FileSystemFileHandle | undefined;
        let writer: Awaited<ReturnType<typeof deviceWriter>> | undefined;
        try {
          const dir = await navigator.storage.getDirectory();
          handle = await dir.getFileHandle(id, { create: true });
          const old = await db.saves.get(id);
          offset = (await handle.getFile()).size;
          etag = old?.etag || "";
          if (offset && !etag)
            throw Error("Missing validator. Clear this copy to restart.");
          await db.saves.put({ id, offset, etag, state: "TRANSFERRING" });
          if (offset && offset === j.total_bytes && etag) {
            await db.saves.put({ id, offset, etag, state: "COMPLETED" });
            await openSaved(j);
            return;
          }
          const r = await fetch(fileUrl(id), {
            signal: AbortSignal.any([c.signal, request.signal]),
            headers: offset
              ? { Range: "bytes=" + offset + "-", "If-Range": etag }
              : {},
          }).catch(() => {
            throw new NetworkInterruption("Connection lost.");
          });
          if ([408, 429, 500, 502, 503, 504].includes(r.status))
            throw new NetworkInterruption("Server temporarily unavailable.");
          if (r.status === 416)
            throw Error("Invalid byte offset. Clear this copy to restart.");
          if (!r.body || !r.ok || !r.headers.get("etag"))
            throw Error(
              "File unavailable. Check expiry or clear the local copy.",
            );
          if (
            offset &&
            (r.status !== 206 ||
              r.headers.get("etag") !== etag ||
              r.headers.get("content-range") !==
                `bytes ${offset}-${Number(j.total_bytes) - 1}/${j.total_bytes}`)
          )
            throw Error(
              "File changed. Clear the local copy before restarting.",
            );
          etag = r.headers.get("etag")!;
          await db.saves.put({ id, offset, etag, state: "TRANSFERRING" });
          writer = await deviceWriter(handle, offset);
          const reader = r.body.getReader();
          const started = performance.now(),
            initial = offset;
          let last = 0;
          while (true) {
            const { done, value } = await reader.read().catch(() => {
              throw new NetworkInterruption("Connection lost.");
            });
            if (done) break;
            if (!wifiAllowed())
              throw new NetworkInterruption("Waiting for Wi-Fi.");
            const count = value.byteLength;
            await writer.write(value);
            offset += count;
            if (Date.now() - last > 350) {
              const elapsed = (performance.now() - started) / 1000;
              await db.saves.put({
                id,
                offset,
                etag,
                state: "TRANSFERRING",
                speed: elapsed > 0.3 ? (offset - initial) / elapsed : undefined,
              });
              last = Date.now();
            }
          }
          const pending = writer;
          writer = undefined;
          await pending.close();
          offset = (await handle.getFile()).size;
          if (offset < Number(j.total_bytes))
            throw new NetworkInterruption("Incomplete transfer.");
          if (offset !== j.total_bytes)
            throw Error("Interrupted. Resume to finish.");
          await db.saves.put({ id, offset, etag, state: "COMPLETED" });
          await openSaved(j);
          return;
        } catch (e) {
          request.abort();
          await writer?.close().catch(() => {});
          if (handle)
            offset = await handle
              .getFile()
              .then((file) => file.size)
              .catch(() => offset);
          const prefs = usePrefs.getState();
          if (
            !c.signal.aborted &&
            e instanceof NetworkInterruption &&
            prefs.retry &&
            attempt < prefs.retries
          ) {
            await db.saves.put({
              id,
              offset,
              etag,
              state: "TRANSFERRING",
              error: `${e.message} Auto-resuming (${attempt + 1}/${prefs.retries}).`,
            });
            await waitForRetry(c.signal, 1000 * 2 ** (attempt + 1));
            if (!c.signal.aborted) continue;
          }
          await db.saves.put({
            id,
            offset,
            etag,
            state: "PAUSED",
            error: c.signal.aborted ? undefined : String(e),
          });
          return;
        } finally {
          request.abort();
        }
      }
    } finally {
      c.abort();
      controllers.delete(id);
    }
  });
}
