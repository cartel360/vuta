// @vitest-environment jsdom
import "fake-indexeddb/auto";
import { it, expect, vi, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClientProvider, QueryClient } from "@tanstack/react-query";
import { Home, singleVideoLink } from "./Home";
import { Row } from "./Manager";
import { type Job, capable, db, usePrefs } from "./data";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const job = {
  id: "abc",
  title: "Example",
  ext: "mp4",
  platform: "Direct",
  status: "DOWNLOADING",
  progress: 50,
  downloaded_bytes: 20,
  total_bytes: 40,
  created: 1,
} as Job;
it("submits authorized links and displays only inspected options", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({ enabled: [], direct: ["example.org"] }),
    )
    .mockResolvedValueOnce(Response.json({ ticket: "t" }))
    .mockResolvedValueOnce(Response.json({ options: [job] }));
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <Home>{null}</Home>
      </QueryClientProvider>
    </MemoryRouter>,
  );
  fireEvent.change(screen.getByLabelText("Media URL"), {
    target: { value: "https://example.org/file" },
  });
  fireEvent.click(screen.getByText("Get Media"));
  expect(await screen.findByText("Example")).toBeTruthy();
  expect(screen.getAllByRole("option")).toHaveLength(1);
  expect(JSON.parse(fetch.mock.calls[1][1].body).authorized).toBe(true);
});
it("updates progress and controls", async () => {
  const f = vi.fn().mockImplementation(async () => Response.json({}));
  vi.stubGlobal("fetch", f);
  const view = render(<Row j={job} refresh={() => {}} />);
  expect(screen.getByRole("progressbar").getAttribute("value")).toBe("50");
  fireEvent.click(screen.getByText("Pause"));
  view.rerender(<Row j={{ ...job, status: "PAUSED" }} refresh={() => {}} />);
  fireEvent.click(screen.getByText("Resume"));
  expect(f.mock.calls.map((call) => call[0])).toEqual([
    "/api/v1/downloads/abc/pause",
    "/api/v1/downloads/abc/resume",
  ]);
});
it("persists offline data and theme and detects fallback", async () => {
  await db.jobs.put(job);
  expect(await db.jobs.get(job.id)).toEqual(job);
  usePrefs.setState({ theme: "Dark" });
  expect(localStorage.getItem("vuta-settings")).toContain("Dark");
  expect(capable()).toBe(false);
});
it("selects the shared video without a Mix and preserves unrelated links", () => {
  expect(
    singleVideoLink("https://youtu.be/gcjWsX34ds0?list=RDgcjWsX34ds0"),
  ).toBe("https://www.youtube.com/watch?v=gcjWsX34ds0");
  const direct = "https://media.example/video.mp4?list=1&v=gcjWsX34ds0";
  expect(singleVideoLink(direct)).toBe(direct);
});
it("switches between paired video and audio and keeps the original ticket index", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ enabled: ["YouTube"], direct: [] }))
    .mockResolvedValueOnce(Response.json({ ticket: "t" }))
    .mockResolvedValueOnce(
      Response.json({
        options: [
          { ...job, audio: true, ext: "m4a" },
          { ...job, height: 360, audio: false, audio_id: "140" },
        ],
      }),
    )
    .mockResolvedValueOnce(Response.json(job));
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <Home>{null}</Home>
      </QueryClientProvider>
    </MemoryRouter>,
  );
  fireEvent.change(screen.getByLabelText("Media URL"), {
    target: { value: "https://youtu.be/gcjWsX34ds0" },
  });
  fireEvent.click(screen.getByText("Get Media"));
  expect(await screen.findByText(/Video with sound/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Audio" }));
  expect(screen.getByRole("option").textContent).toContain("M4A");
  fireEvent.click(screen.getByRole("button", { name: "Video" }));
  fireEvent.click(screen.getByText("Download"));
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(4));
  expect(JSON.parse(fetch.mock.calls[3][1].body).choice).toBe(1);
});
it("offers a non-destructive resume after the previous missing validator failure", async () => {
  const fetch = vi
    .fn()
    .mockImplementation(async () => Response.json({ status: "QUEUED" }));
  vi.stubGlobal("fetch", fetch);
  render(
    <Row
      j={{
        ...job,
        status: "FAILED",
        error: "No continuation validator. Retry to restart from zero.",
      }}
      refresh={() => {}}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Resume" }));
  expect(fetch.mock.calls[0][0]).toBe("/api/v1/downloads/abc/resume");
});
