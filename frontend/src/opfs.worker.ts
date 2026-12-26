/// <reference lib="webworker" />
// Only one writer can own a file. The caller holds the Web Lock for this job.
let file: FileSystemSyncAccessHandle | undefined;
let pos = 0;
let flushed = 0;
self.onmessage = async ({
  data,
}: MessageEvent<FileSystemFileHandle | Uint8Array | null>) => {
  try {
    if (data === null) {
      file?.flush();
      file?.close();
      file = undefined;
    } else if (data instanceof Uint8Array) {
      if (!file) throw Error("No open file.");
      let n = 0;
      while (n < data.byteLength) {
        const count = file.write(data.subarray(n), { at: pos });
        if (!count) throw Error("Device storage is full.");
        pos += count;
        n += count;
      }
      if (pos - flushed >= 4 * 1024 * 1024) {
        file.flush();
        flushed = pos;
      }
    } else {
      file = await data.createSyncAccessHandle();
      pos = flushed = file.getSize();
    }
    self.postMessage({ pos });
  } catch (e) {
    file?.close();
    file = undefined;
    self.postMessage({ error: String(e) });
  }
};
export {};
