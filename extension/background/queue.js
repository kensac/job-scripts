// The apply queue: the postings on the person's board they have yet to apply
// to, on a system this build can fill (GET /user/apply/queue). The popup lists
// it and "Open next job" walks it in the current tab: open, fill, submit, next.
//
// What was opened this browser session is kept in session storage, so Next
// moves on past a posting the person looked at and left, instead of offering
// it again until they apply or hide it.

// How many postings one read asks for: one popup's height of rows. Chrome
// caps a popup at 600px tall and a queue row is 80px, so each Show more reads
// about one more screen.
export const QUEUE_STEP = 7;
const OPENED = "queue:opened";

export class ApplyQueue {
  constructor(storage, call, adapters, tabs) {
    this.storage = storage;
    this.call = call;
    this.ats = adapters.join(",");
    this.tabs = tabs;
  }

  page(after) {
    const query = new URLSearchParams({ first: String(QUEUE_STEP), ats: this.ats });
    if (after) query.set("after", after);
    return this.call({ path: `user/apply/queue?${query}` });
  }

  async opened() {
    return new Set((await this.storage.get(OPENED))[OPENED] || []);
  }

  async open({ job, tabId, newTab }) {
    if (!job || typeof job.url !== "string" || !/^https:\/\//.test(job.url)) return { ok: false, error: "not a posting url" };
    const opened = await this.opened();
    opened.add(job.job_id);
    await this.storage.set({ [OPENED]: [...opened] });
    if (newTab || tabId === undefined) {
      await this.tabs.create({ url: job.url, active: !newTab });
    } else {
      // A submission this tab already recorded would otherwise greet the next
      // posting on the same site. One confirmed but not yet saved stays, so
      // its Retry saving survives.
      const all = await this.storage.get(null);
      const done = Object.keys(all).filter((key) => key.startsWith(`submission:${tabId}:`) && all[key]?.status === "recorded");
      if (done.length) await this.storage.remove(done);
      await this.tabs.update(tabId, { url: job.url });
    }
    return { ok: true, job };
  }

  // The first posting not opened this session and not the page already in
  // the tab, read a step at a time until one turns up or the queue ends.
  async next({ tabId, tabUrl }) {
    const opened = await this.opened();
    let after = null;
    for (;;) {
      const res = await this.page(after);
      if (!res.ok) return res;
      const { nodes, page_info: info, total_count: total } = res.json;
      const job = nodes.find((node) => !opened.has(node.job_id) && !(tabUrl && tabUrl.startsWith(node.url)));
      if (job) return this.open({ job, tabId });
      if (!info.has_next_page) return { ok: false, empty: total === 0, exhausted: total > 0, total };
      after = info.end_cursor;
    }
  }

  async restart() {
    await this.storage.remove(OPENED);
    return { ok: true };
  }

  hide({ jobId }) {
    if (!Number.isInteger(jobId)) return Promise.resolve({ ok: false, error: "no job" });
    return this.call({ path: `user/jobs/${jobId}`, method: "PATCH", body: { hidden: true } });
  }

  handle(msg, sender) {
    const tabId = msg.tabId ?? sender?.tab?.id;
    const tabUrl = msg.tabUrl ?? sender?.tab?.url;
    if (msg.action === "page") return this.page(msg.after);
    if (msg.action === "opened") return this.opened().then((ids) => ({ ok: true, json: [...ids] }));
    if (msg.action === "next") return this.next({ tabId, tabUrl });
    if (msg.action === "open") return this.open({ job: msg.job, tabId, newTab: !!msg.newTab });
    if (msg.action === "hide") return this.hide({ jobId: msg.jobId });
    if (msg.action === "restart") return this.restart();
    return Promise.resolve({ ok: false, error: "unknown queue action" });
  }
}
