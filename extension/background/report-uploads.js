import { REPORT_UPLOAD_PREFIX } from "../report-queue.js";

// The API's bounds on an upload. A chunk over REPORT_CHUNK_BYTES
// (src/api/apply/report_storage.py) is refused with a 413, and a url or note
// over ReportUploadStart's lengths (src/api/routers/apply_routes/report_uploads.py)
// with a 422, which no retry clears.
const CHUNK_BYTES = 64 * 1024;
const URL_MAX = 2000;
const NOTE_MAX = 4000;

// A report goes to the Job Tracker it was captured for. A content script
// stores it without knowing which that is, so each record is addressed to
// the current instance's URL the first time the queue sees it, and every
// record still unaddressed is addressed to the old instance before a switch.
// request(path, method, body, url) sends it there with that instance's
// current connection; current() resolves the current instance's URL.
export class ReportUploadQueue {
  constructor(storage, request, current) {
    this.storage = storage;
    this.request = request;
    this.current = current;
    this.running = null;
  }

  /** Address every unaddressed record to the instance at `instance` (its URL). */
  async claim(instance) {
    if (!instance) return;
    for (const key of await this.keys()) {
      const record = (await this.storage.get(key))[key];
      if (record && !record.instance) await this.storage.set({ [key]: { ...record, instance } });
    }
  }

  async keys() {
    return (await this.storage.getKeys()).filter((key) => key.startsWith(REPORT_UPLOAD_PREFIX));
  }

  async pump() {
    if (this.running) return this.running;
    this.running = this._pump()
      .catch((error) => { console.warn("Page report queue will retry", error); })
      .finally(() => { this.running = null; });
    return this.running;
  }

  async _pump() {
    await this.claim(await this.current());
    for (const key of await this.keys()) {
      const record = (await this.storage.get(key))[key];
      // Captured while unconnected: kept until there is somewhere to send it.
      if (!record || !record.instance) continue;
      try {
        await this.upload(record);
        await this.storage.remove(key);
      } catch (error) {
        console.warn("Page report upload will retry", error);
      }
    }
  }

  async upload(record) {
    const bytes = new TextEncoder().encode(record.page);
    const chunkCount = Math.max(1, Math.ceil(bytes.length / CHUNK_BYTES));
    const path = `user/apply/report-uploads/${record.id}`;
    const send = (route, method, body) => this.request(route, method, body, record.instance);
    const started = await send("user/apply/report-uploads", "POST", {
      id: record.id, url: record.url.slice(0, URL_MAX), note: record.note.slice(0, NOTE_MAX),
      title: record.title, field_count: record.field_count,
      chunk_count: chunkCount,
    });
    if (!started.ok) throw new Error(`report start failed (${started.status})`);
    if (typeof started.json?.report_id === "number") return;
    if (started.json?.report_id !== null) throw new Error("report start receipt is missing");
    for (let index = 0; index < chunkCount; index += 1) {
      const part = bytes.subarray(index * CHUNK_BYTES, (index + 1) * CHUNK_BYTES);
      const received = await send(`${path}/chunks/${index}`, "PUT", part);
      if (!received.ok) throw new Error(`report chunk ${index} failed (${received.status})`);
    }
    const completed = await send(`${path}/complete`, "POST");
    if (!completed.ok || typeof completed.json?.id !== "number") {
      throw new Error(`report completion failed (${completed.status})`);
    }
  }
}
