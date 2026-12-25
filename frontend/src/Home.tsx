import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import {
  Clipboard,
  Link2,
  ArrowDownToLine,
  ArrowRight,
  Globe,
  Film,
  Music2,
} from "lucide-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button } from "./components/ui/button";
import { api, type Media, type Job, usePrefs } from "./data";

export const bytes = (n?: number | null) =>
  n == null
    ? "Unknown size"
    : n < 1000
      ? n + " B"
      : n < 1e6
        ? (n / 1000).toFixed(1) + " KB"
        : n < 1e9
          ? (n / 1e6).toFixed(1) + " MB"
          : (n / 1e9).toFixed(2) + " GB";
export function Thumb({ m }: { m: Media }) {
  return (
    <div className="thumb">
      {m.thumbnail ? (
        <img src={m.thumbnail} alt="" referrerPolicy="no-referrer" />
      ) : m.audio ? (
        <Music2 />
      ) : (
        <Film />
      )}
    </div>
  );
}
export function Platforms() {
  const { data } = useQuery({
    queryKey: ["platforms"],
    queryFn: () => api<{ enabled: string[]; direct: string[] }>("platforms"),
    retry: false,
    refetchInterval: ({ state }) => {
      const sources = state.data;
      return !sources || (!sources.enabled.length && !sources.direct.length)
        ? 5000
        : 60000;
    },
  });
  const available = (name: string) => !data || data.enabled.includes(name);
  const direct = !data || data.direct.length > 0;
  if (data && !data.enabled.length && !direct)
    return (
      <p>
        New downloads are disabled. Ask the operator to enable an authorized
        source.
      </p>
    );
  return (
    <div className="platforms">
      {available("YouTube") && (
        <span>
          <svg viewBox="0 0 24 18">
            <rect width="24" height="18" rx="5" fill="#f03" />
            <path d="M10 5v8l7-4" fill="white" />
          </svg>
          YouTube
        </span>
      )}
      {available("TikTok") && (
        <span>
          <Music2 fill="currentColor" className="tiktok" />
          TikTok
        </span>
      )}
      {available("X") && (
        <span>
          <svg viewBox="0 0 24 24" fill="currentColor">
            <path d="M2 2h6l6 8 7-8h2l-8 9 8 11h-6L10 13l-8 9H0l9-10zm3 2 13 16h2L7 4z" />
          </svg>
          Twitter / X
        </span>
      )}
      {direct && (
        <span>
          <Globe />
          Direct links
        </span>
      )}
    </div>
  );
}
export function singleVideoLink(input: string) {
  const link = new URL(input.trim());
  if (link.protocol !== "https:" || link.username || link.password || link.port)
    return input.trim();
  const short =
    link.hostname === "youtu.be" || link.hostname === "www.youtu.be";
  const youtube =
    link.hostname === "youtube.com" || link.hostname.endsWith(".youtube.com");
  const ids = link.searchParams.getAll("v");
  const id = short
    ? link.pathname.slice(1)
    : youtube && link.pathname === "/watch" && ids.length === 1
      ? ids[0]
      : null;
  return id && /^[a-zA-Z0-9_-]{11}$/.test(id)
    ? "https://www.youtube.com/watch?v=" + id
    : input.trim();
}
export function Home({ children }: { children: React.ReactNode }) {
  const params = new URLSearchParams(location.search);
  const [url, setUrl] = useState(
    params.get("url") || params.get("text")?.match(/https?:\/\/\S+/)?.[0] || "",
  );
  const [choice, setChoice] = useState(0),
    [message, say] = useState("");
  const prefs = usePrefs(),
    go = useNavigate();
  const inspect = useMutation({
    mutationFn: async () => {
      const { ticket } = await api<{ ticket: string }>("media/inspect", {
        url: singleVideoLink(url),
        authorized: true,
      });
      for (let i = 0; i < 65; i++) {
        const { options } = await api<{ options: Media[] | null }>(
          "media/inspect/" + ticket,
        );
        if (options) {
          const score = (m: Media) =>
            (m.ext.toUpperCase() === prefs.format ? 10000 : 0) +
            (prefs.quality === m.height + "p" ? 5000 : 0) +
            (m.height || 0);
          setChoice(
            options.reduce(
              (best, m, i) => (score(m) > score(options[best]) ? i : best),
              0,
            ),
          );
          return { ticket, options };
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      throw Error("Inspection timed out. Try again.");
    },
  });
  const download = useMutation({
    mutationFn: () =>
      api<Job>("downloads", {
        ticket: inspect.data?.ticket,
        choice,
        slots: prefs.slots,
        retries: prefs.retry ? prefs.retries : 0,
      }),
    onSuccess: () => go("/downloads"),
  });
  const m = inspect.data?.options[choice];
  return (
    <>
      <section className="hero">
        <div className="wave" aria-hidden>
          {[1, -1].map((side) => (
            <svg key={side} viewBox="0 0 340 160" preserveAspectRatio="none">
              {Array.from({ length: 49 }, (_, i) => {
                const h =
                  3 +
                  Math.abs(Math.cos(i * 0.146 + side * 0.7)) ** 3 *
                    (56 + 13 * Math.sin(i * 0.38));
                return <path key={i} d={`M${i * 7} ${80 - h}v${2 * h}`} />;
              })}
            </svg>
          ))}
        </div>
        <h1>
          Your media. <em>Your pace.</em>
        </h1>
        <p>Paste a link, choose your quality and download at your own pace.</p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            say("");
            download.reset();
            inspect.mutate();
          }}
        >
          <div className="field">
            <Link2 />
            <input
              type="url"
              required
              aria-label="Media URL"
              placeholder="Paste a media link here…"
              value={url}
              disabled={inspect.isPending}
              onChange={(e) => {
                setUrl(e.target.value);
                inspect.reset();
                say("");
              }}
            />
            <Button
              type="button"
              variant="ghost"
              disabled={inspect.isPending}
              onClick={async () => {
                try {
                  setUrl(await navigator.clipboard.readText());
                  inspect.reset();
                } catch {
                  say("Clipboard unavailable. Paste into the field manually.");
                }
              }}
            >
              <Clipboard />
              Paste
            </Button>
          </div>
          <Button variant="default" disabled={inspect.isPending}>
            <ArrowDownToLine />
            {inspect.isPending ? "Inspecting…" : "Get Media"}
          </Button>
        </form>
        <Platforms />
        <small>
          By continuing, you confirm you have permission to download under the{" "}
          <Link to="/terms">terms</Link>.
        </small>
        {(message || inspect.error || download.error) && (
          <p role="alert">
            {message || inspect.error?.message || download.error?.message}
          </p>
        )}
      </section>
      {m && (
        <article className="panel preview">
          <Thumb m={m} />
          <div className="grow min-w-0">
            <h3>{m.title}</h3>
            <p>
              {[
                m.platform,
                m.creator,
                m.duration && Math.round(m.duration) + "s",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
          <div className="preview-options">
            <div className="actions" role="group" aria-label="Media type">
              {[false, true].map((audio) => {
                const index =
                  inspect.data?.options.findIndex((o) => !!o.audio === audio) ??
                  -1;
                if (index < 0) return null;
                return (
                  <Button
                    key={String(audio)}
                    aria-pressed={!!m.audio === audio}
                    variant={!!m.audio === audio ? "default" : "outline"}
                    onClick={() => setChoice(index)}
                  >
                    {audio ? <Music2 /> : <Film />}
                    {audio ? "Audio" : "Video"}
                  </Button>
                );
              })}
            </div>
            <select
              aria-label="Format"
              value={choice}
              onChange={(e) => setChoice(+e.target.value)}
            >
              {inspect.data?.options.map(
                (o, i) =>
                  !!o.audio === !!m.audio && (
                    <option key={i} value={i}>
                      {o.audio
                        ? "Audio"
                        : o.height
                          ? "Video · " + o.height + "p"
                          : "Video"}{" "}
                      · {o.ext.toUpperCase()} · {bytes(o.size)}
                    </option>
                  ),
              )}
            </select>
            {m.audio_id && (
              <small>Video with sound · size before merging</small>
            )}
          </div>
          <Button
            variant="default"
            disabled={download.isPending}
            onClick={() => download.mutate()}
          >
            Download
          </Button>
        </article>
      )}
      <div className="heading">
        <h2>Recent downloads</h2>
        <Link to="/downloads">
          View all <ArrowRight />
        </Link>
      </div>
      {children}
    </>
  );
}
