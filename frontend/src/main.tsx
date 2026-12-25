import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Routes, Route, NavLink, Link } from "react-router-dom";
import {
  QueryClientProvider,
  QueryClient,
  useQuery,
} from "@tanstack/react-query";
import { useLiveQuery } from "dexie-react-hooks";
import { useRegisterSW } from "virtual:pwa-register/react";
import {
  House,
  Download,
  History,
  Settings2,
  Moon,
  Sun,
  Monitor,
  ArrowDownToLine,
} from "lucide-react";
import { Button } from "./components/ui/button";
import { db, usePrefs, discard, api, type Job, recover } from "./data";
import { Manager, active, run } from "./Manager";
import { Home, bytes } from "./Home";
import "@fontsource-variable/geist";
import "./style.css";
const client = new QueryClient();
const navigation = [
  ["Home", "/", House],
  ["Downloads", "/downloads", Download],
  ["History", "/history", History],
  ["Settings", "/settings", Settings2],
] as const;
const themes = ["System", "Light", "Dark"];
function Settings() {
  const p = usePrefs();
  const [size, set] = useState<number>();
  const measure = () => navigator.storage?.estimate().then((x) => set(x.usage));
  useEffect(() => {
    void measure();
  }, []);
  const choices = {
    theme: themes,
    quality: ["Best", "1080p", "720p", "480p", "360p"],
    format: ["MP4", "WebM", "M4A", "MP3"],
    slots: [1, 2, 3],
    retries: [0, 1, 2, 3, 4, 5],
    language: ["English"],
  };
  const labels = {
    theme: "Appearance",
    quality: "Preferred video quality",
    format: "Preferred format",
    slots: "Simultaneous server downloads",
    retries: "Retry limit",
    language: "Language",
    notify: "Notify when ready",
    wifi: "Wi-Fi only for saves (when detectable)",
    retry: "Retry interruptions",
  };
  return (
    <>
      <h1>Settings</h1>
      <section className="panel settings">
        {(Object.keys(choices) as (keyof typeof choices)[]).map((k) => (
          <label key={k}>
            {labels[k]}
            <select
              value={p[k]}
              onChange={(e) =>
                usePrefs.setState({
                  [k]:
                    typeof p[k] === "number" ? +e.target.value : e.target.value,
                })
              }
            >
              {choices[k].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
        ))}
        {(["retry", "notify", "wifi"] as const).map((k) => (
          <label key={k}>
            {labels[k]}
            <input
              type="checkbox"
              checked={p[k]}
              onChange={async (e) => {
                const on = e.target.checked;
                if (
                  k === "notify" &&
                  on &&
                  (!("Notification" in window) ||
                    (await Notification.requestPermission()) !== "granted")
                )
                  return alert("Notifications are unavailable or blocked.");
                usePrefs.setState({ [k]: on });
              }}
            />
          </label>
        ))}
        <div>
          Local storage · {bytes(size)}
          <Button
            onClick={() =>
              run(
                (async () => {
                  for (const s of await db.saves.toArray())
                    if (s.state === "PAUSED") await discard(s.id);
                  await measure();
                })(),
              )
            }
          >
            Clear partial saves
          </Button>
        </div>
        <div>
          Download history<Link to="/history">Manage history</Link>
        </div>
      </section>
    </>
  );
}
type Install = Event & { prompt: () => Promise<void> };
function App() {
  const theme = usePrefs((p) => p.theme);
  const Icon = theme === "System" ? Monitor : theme === "Dark" ? Moon : Sun;
  const [install, setInstall] = useState<Install>(),
    [online, connect] = useState(navigator.onLine),
    [live, setLive] = useState(false);
  const {
    needRefresh: [update],
    updateServiceWorker,
  } = useRegisterSW();
  const jobs = useLiveQuery(() =>
    db.jobs.orderBy("created").reverse().toArray(),
  );
  const saves = useLiveQuery(() => db.saves.toArray());
  const count = (jobs || []).filter(
    (j) =>
      active.includes(j.status) ||
      saves?.some((s) => s.id === j.id && s.state === "TRANSFERRING"),
  ).length;
  const query = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("downloads?limit=500"),
    refetchInterval: live ? false : 5000,
    retry: 1,
  });
  const refresh = () => {
    void query.refetch();
  };
  useEffect(() => {
    const change = () => connect(navigator.onLine);
    const prompt = (e: Event) => {
      e.preventDefault();
      setInstall(e as Install);
    };
    window.addEventListener("online", change);
    window.addEventListener("offline", change);
    window.addEventListener("beforeinstallprompt", prompt);
    if (navigator.locks) run(recover());
    return () => {
      window.removeEventListener("online", change);
      window.removeEventListener("offline", change);
      window.removeEventListener("beforeinstallprompt", prompt);
    };
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  useEffect(() => {
    if (!query.data) return;
    const rows = query.data;
    run(
      db.transaction("rw", db.jobs, async () => {
        const prior = await db.jobs.toArray();
        for (const row of rows)
          if (
            row.status === "READY" &&
            prior.some((x) => x.id === row.id && x.status !== "READY") &&
            usePrefs.getState().notify &&
            "Notification" in window &&
            Notification.permission === "granted"
          )
            navigator.serviceWorker
              ?.getRegistration()
              .then((reg) =>
                reg?.showNotification("Ready to save", { body: row.title }),
              );
        await db.jobs.clear();
        await db.jobs.bulkPut(rows);
      }),
    );
  }, [query.data]);
  useEffect(() => {
    if (!online || !query.isSuccess) return;
    let socket: WebSocket,
      timer: number,
      stop = false;
    function start() {
      socket = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/api/v1/ws/downloads",
      );
      socket.onmessage = (e) => {
        setLive(true);
        client.setQueryData(["jobs"], JSON.parse(e.data));
        clearTimeout(timer);
        timer = window.setTimeout(() => socket.close(), 30000);
      };
      socket.onclose = () => {
        setLive(false);
        clearTimeout(timer);
        if (!stop) timer = window.setTimeout(start, 4000);
      };
    }
    start();
    return () => {
      stop = true;
      clearTimeout(timer);
      socket.close();
    };
  }, [online, query.isSuccess]);
  const manager = (mode: string) =>
    jobs && (jobs.length || !query.isLoading) ? (
      <Manager key={mode} mode={mode} jobs={jobs} refresh={refresh} />
    ) : (
      <div className="panel animate-pulse h-44" />
    );
  return (
    <>
      <header>
        <div className="bar">
          <Link className="brand" to="/">
            <img src="/logo.svg" alt="" />
            vuta<span>.</span>
          </Link>
          <nav>
            {navigation.map(([name, path, Symbol]) => (
              <NavLink key={name} to={path}>
                <Symbol />
                {name}
                {name === "Downloads" && count > 0 && <b>{count}</b>}
              </NavLink>
            ))}
          </nav>
          <div className="actions">
            {install && (
              <Button
                onClick={() => {
                  void install.prompt();
                  setInstall(undefined);
                }}
              >
                <ArrowDownToLine />
                Install
              </Button>
            )}
            <Button
              aria-label={"Theme: " + theme}
              title={"Theme: " + theme}
              onClick={() =>
                usePrefs.setState({
                  theme: themes[(themes.indexOf(theme) + 1) % 3],
                })
              }
            >
              <Icon />
            </Button>
          </div>
        </div>
      </header>
      <main>
        {!online ? (
          <aside>
            Offline · Showing saved information. Reconnect to start or resume.
          </aside>
        ) : (
          query.isError && <aside>Server unavailable. Reconnecting…</aside>
        )}
        {update && (
          <Button onClick={() => updateServiceWorker(true)}>
            Update Vuta and reload
          </Button>
        )}
        <Routes>
          <Route path="/" element={<Home>{manager("Home")}</Home>} />
          <Route path="/downloads" element={manager("Downloads")} />
          <Route path="/history" element={manager("History")} />
          <Route path="/settings" element={<Settings />} />
          <Route
            path="/terms"
            element={
              <>
                <h1>Terms of use</h1>
                <p>
                  Only submit media you have permission to download and whose
                  platform allows retrieval. Never submit credentials, paid,
                  private or protected content. Availability depends on the
                  operator and the source. Keep backups of your own files.
                </p>
              </>
            }
          />
          <Route
            path="/privacy"
            element={
              <>
                <h1>Privacy</h1>
                <p>
                  A private cookie identifies your queue for up to 30 days. Vuta
                  stores source URLs and metadata on the server for retries.
                  Default retention is 24 hours for prepared and paused files,
                  12 hours for failed files and 30 days for history after
                  expiry. The source may see server requests and your browser
                  may request public thumbnails. Local settings and device
                  copies remain in browser storage until cleared or evicted.
                  Remove entries in History before leaving a shared device.
                </p>
              </>
            }
          />
        </Routes>
      </main>
      <footer>
        <span>Vuta sasa, enjoy baadaye.</span>
        <Link to="/privacy">Privacy</Link>
        <Link to="/terms">Terms</Link>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
);
