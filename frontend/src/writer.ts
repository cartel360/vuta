type Writer = {
  write: (data: Uint8Array<ArrayBuffer>) => Promise<void>;
  close: () => Promise<void>;
};

export async function deviceWriter(
  handle: FileSystemFileHandle,
  start: number,
): Promise<Writer> {
  if (typeof Worker !== "undefined") {
    const worker = new Worker(new URL("./opfs.worker.ts", import.meta.url), {
      type: "module",
    });
    function send(data: FileSystemFileHandle | Uint8Array<ArrayBuffer> | null) {
      return new Promise<number>((resolve, reject) => {
        worker.onmessage = ({ data }) =>
          data.error ? reject(Error(data.error)) : resolve(data.pos);
        worker.onerror = () => reject(Error("Device storage worker stopped."));
        worker.postMessage(
          data,
          data instanceof Uint8Array ? [data.buffer] : [],
        );
      });
    }
    try {
      const position = await send(handle);
      if (position === start) {
        return {
          async write(chunk) {
            await send(chunk);
          },
          async close() {
            try {
              await send(null);
            } finally {
              worker.terminate();
            }
          },
        };
      }
      worker.terminate();
    } catch {
      worker.terminate();
    }
    if ((await handle.getFile()).size !== start)
      throw Error("Local file changed. Reopen the download.");
  }
  // Browsers without synchronous OPFS handles need to close to commit changes.
  let stream: FileSystemWritableFileStream | undefined;
  let pos = start,
    checkpoint = start;
  return {
    async write(chunk) {
      if (!stream) {
        stream = await handle.createWritable({ keepExistingData: true });
        await stream.seek(pos);
      }
      await stream.write(chunk);
      pos += chunk.length;
      if (pos - checkpoint >= Math.max(16777216, checkpoint / 4)) {
        await stream.close();
        stream = undefined;
        checkpoint = pos;
      }
    },
    async close() {
      await stream?.close();
    },
  };
}
