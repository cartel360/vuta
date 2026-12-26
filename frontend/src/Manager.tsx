import { useState } from "react";
import { useLiveQuery } from "dexie-react-hooks";
import {
  ArrowDownToLine,
  Pause,
  Play,
  Trash2,
  X,
  RotateCcw,
  FolderDown,
} from "lucide-react";
import { Button } from "./components/ui/button";
import {
  type Job,
  type Save,
  db,
  api,
  pause,
  discard,
  transfer,
  openSaved,
  capable,
  wifiAllowed,
  fileUrl,
  exportFile,
} from "./data";
import { Thumb, bytes } from "./Home";
export const active = ["DOWNLOADING", "PROCESSING", "PAUSING"];
const history = ["CANCELLED", "READY", "EXPIRED", "FAILED"];
export const run = (fn: Promise<unknown>) => fn.catch((e) => alert(e.message));
export function Empty() {
  return (
    <div className="empty panel">
      <div className="art">
        <FolderDown />
      </div>
      <h3>No downloads yet</h3>
      <p>Paste a link above to start your first download.</p>
    </div>
  );
}
export function Row({
  j,
  s,
  refresh,
}: {
  j: Job;
  s?: Save;
  refresh: () => void;
}) {
  const status = j.status,
    id = j.id;
  const canRecover =
    status === "FAILED" &&
    (j.error?.startsWith("No continuation validator.") ||
      j.error?.startsWith("Network interrupted.") ||
      (j.downloaded_bytes > 0 && !j.error?.includes("Retry to restart")));
  const action = async (a: string) => {
    if (
      a === "retry" &&
      canRecover &&
      !confirm(
        "Restarting discards the partial file. Choose Resume instead to keep it. Restart?",
      )
    )
      return;
    const updated = await api<Job>("downloads/" + id + "/" + a, {});
    if (a === "resume" && updated.status === "FAILED")
      throw Error(
        "This server cannot resume the saved job. Check that the API and worker are up to date.",
      );
    refresh();
  };
  const remove = async () => {
    await api("downloads/" + id, null);
    await discard(id);
    refresh();
  };
  const device = s && s.state !== "COMPLETED";
  const amount = device ? s.offset : j.downloaded_bytes;
  const progress =
    device && j.total_bytes ? (100 * amount) / j.total_bytes : j.progress;
  const label =
    s?.state === "COMPLETED"
      ? "Saved in Vuta"
      : device
        ? "Device · " + s.state.toLowerCase()
        : status === "READY"
          ? "Ready to save"
          : status.toLowerCase();
  const verifying =
    status === "DOWNLOADING" && j.error?.startsWith("Verifying saved bytes");
  const start = () => run(transfer(j));
  const speed = device ? s.speed : j.speed_bytes_per_second;
  const eta = device
    ? speed && j.total_bytes
      ? Math.round((j.total_bytes - amount) / speed)
      : null
    : j.eta_seconds;
  return (
    <article className="row">
      <Thumb m={j} />
      <div className="grow min-w-0">
        <h3>{j.title}</h3>
        <p>
          {[
            j.platform,
            j.ext.toUpperCase(),
            j.height && j.height + "p",
            bytes(amount) + " / " + bytes(j.total_bytes),
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {(device || active.includes(status)) && (
          <progress max="100" value={progress ?? undefined} />
        )}
        <div className="state">
          {verifying ? j.error : label}{" "}
          {!verifying &&
            progress != null &&
            (device || status === "DOWNLOADING") &&
            " · " + progress.toFixed(1) + "%"}{" "}
          {!!speed && " · " + bytes(speed) + "/s"}{" "}
          {!verifying && eta != null && " · " + eta + "s left"}
        </div>
        <details>
          <summary>Details</summary>
          {new Date(j.created * 1000).toLocaleString()} · Server{" "}
          {status.toLowerCase()} ·{" "}
          {j.resumable
            ? "Source validator available"
            : "Source resume unconfirmed"}
          <br />
          {j.creator} {j.duration && j.duration + " seconds"}
        </details>
        {!verifying && (j.error || s?.error) && (
          <p role={canRecover ? "status" : "alert"}>
            {j.error?.startsWith("No continuation validator.")
              ? "Saved partial file available. Resume will verify the existing bytes before continuing."
              : j.error || s?.error}
          </p>
        )}
      </div>
      <div className="actions">
        {["DOWNLOADING", "PROCESSING", "QUEUED"].includes(status) && (
          <Button onClick={() => run(action("pause"))}>
            <Pause />
            Pause
          </Button>
        )}
        {(status === "PAUSED" || canRecover) && (
          <Button onClick={() => run(action("resume"))}>
            <Play />
            Resume
          </Button>
        )}
        {!history.includes(status) && (
          <Button aria-label="Cancel" onClick={() => run(action("cancel"))}>
            <X />
          </Button>
        )}
        {["FAILED", "EXPIRED", "CANCELLED"].includes(status) && (
          <Button onClick={() => run(action("retry"))}>
            <RotateCcw />
            Retry from start
          </Button>
        )}
        {s?.state === "COMPLETED" ? (
          <Button onClick={() => run(openSaved(j))}>Export copy</Button>
        ) : s?.state === "TRANSFERRING" ? (
          <Button onClick={() => pause(id)}>Pause save</Button>
        ) : (
          status === "READY" && (
            <Button variant="default" onClick={start}>
              <ArrowDownToLine />
              {s ? "Resume save" : "Save to device"}
            </Button>
          )
        )}
        {s?.error && s.state === "PAUSED" && status === "READY" && (
          <Button
            onClick={() =>
              wifiAllowed()
                ? exportFile(fileUrl(j.id), j)
                : alert("Connect to Wi-Fi first.")
            }
          >
            Use browser download
          </Button>
        )}
        {s && s.state !== "TRANSFERRING" && (
          <Button onClick={() => run(discard(id))}>Clear copy</Button>
        )}
        {history.includes(status) && s?.state !== "TRANSFERRING" && (
          <Button aria-label="Remove" onClick={() => run(remove())}>
            <Trash2 />
          </Button>
        )}
      </div>
    </article>
  );
}
export function Manager({
  jobs,
  refresh,
  mode,
}: {
  jobs: Job[];
  refresh: () => void;
  mode: string;
}) {
  const saves = useLiveQuery(() => db.saves.toArray()) || [];
  const [filter, set] = useState("All"),
    [search, find] = useState(""),
    [platform, source] = useState(""),
    [format, ext] = useState(""),
    [asc, sort] = useState(false);
  const past = mode === "History",
    home = mode === "Home";
  const list = jobs.filter((j) => {
    const state = saves.find((s) => s.id === j.id)?.state || j.status;
    if (past)
      return (
        history.includes(j.status) &&
        j.title.toLowerCase().includes(search.toLowerCase()) &&
        (!platform || platform === j.platform) &&
        (!format || format === j.ext)
      );
    return (
      filter === "All" ||
      filter.toUpperCase() === state ||
      (filter === "Active" && [...active, "TRANSFERRING"].includes(state))
    );
  });
  const bulk = async (a: string) => {
    await api("downloads/bulk/" + a, {});
    for (const s of saves) {
      if (a === "pause" && s.state === "TRANSFERRING") pause(s.id);
      const j = jobs.find((j) => j.id === s.id);
      if (
        a === "resume" &&
        s.state === "PAUSED" &&
        j?.status === "READY" &&
        wifiAllowed()
      )
        run(transfer(j));
    }
    refresh();
  };
  const clear = async () => {
    if (!confirm("Remove these entries and their stored files?")) return;
    for (const j of jobs)
      if (
        past
          ? history.includes(j.status)
          : saves.some((s) => s.id === j.id && s.state === "COMPLETED")
      ) {
        if (saves.some((s) => s.id === j.id && s.state === "TRANSFERRING"))
          continue;
        await api("downloads/" + j.id, null);
        await discard(j.id);
      }
    refresh();
  };
  if (home && !jobs.length) return <Empty />;
  return (
    <>
      {!home && (
        <>
          <div className="heading">
            <h1>{mode}</h1>
            <div className="actions">
              {!past && (
                <>
                  <Button onClick={() => run(bulk("pause"))}>Pause all</Button>
                  <Button onClick={() => run(bulk("resume"))}>
                    Resume all
                  </Button>
                </>
              )}
              <Button onClick={() => run(clear())}>
                Clear {past ? "history" : "completed"}
              </Button>
            </div>
          </div>
          {past ? (
            <div className="actions">
              <input
                placeholder="Search titles"
                value={search}
                onChange={(e) => find(e.target.value)}
              />
              <select
                aria-label="Platform"
                onChange={(e) => source(e.target.value)}
              >
                <option value="">All platforms</option>
                {[...new Set(jobs.map((j) => j.platform))].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
              <select aria-label="Format" onChange={(e) => ext(e.target.value)}>
                <option value="">All formats</option>
                {[...new Set(jobs.map((j) => j.ext))].map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
              <Button onClick={() => sort(!asc)}>
                {asc ? "Oldest" : "Newest"} first
              </Button>
            </div>
          ) : (
            <div className="filters">
              {[
                "All",
                "Active",
                "Queued",
                "Paused",
                "Ready",
                "Completed",
                "Failed",
              ].map((f) => (
                <Button
                  key={f}
                  variant={filter === f ? "default" : "ghost"}
                  onClick={() => set(f)}
                >
                  {f}
                </Button>
              ))}
            </div>
          )}
          <p>
            {capable()
              ? "Ready files stay on the server until expiry. Keep Vuta open during device saves."
              : "Your browser manages saves. In-app device resume is unavailable."}
          </p>
        </>
      )}
      <div className="panel">
        {!list.length && (
          <p className="p-10 text-center">No matching downloads.</p>
        )}
        {(asc ? list.reverse() : list)
          .slice(0, home ? 3 : undefined)
          .map((j) => (
            <Row
              key={j.id}
              j={j}
              s={saves.find((s) => s.id === j.id)}
              refresh={refresh}
            />
          ))}
      </div>
    </>
  );
}
