import React, { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { queueMiss } from "./queue-copy.js";
import { pairsByHand } from "../background/instance.js";
import { formatAge, formatPay, formatPlaces } from "./posting-facts";

// The toolbar popup: what this tab is, and the apply queue. Everything it
// does goes through the background worker (`bridge.send`), so the popup holds
// no session and no queue of its own; the preview harness swaps the bridge.

export interface QueuedPosting {
  job_id: number;
  company: string | null;
  title: string | null;
  locations: string[];
  url: string;
  ats: string;
  date_posted: string | null;
  added_at: string;
  comp_min: number | null;
  comp_max: number | null;
  comp_text: string | null;
  comp_currency: string | null;
  comp_period: string | null;
  closed_verdict: "open" | "closed" | null;
}

interface QueuePage {
  nodes: QueuedPosting[];
  page_info: { end_cursor: string | null; has_next_page: boolean };
  total_count: number;
}

interface Reply<T = unknown> {
  ok: boolean;
  status?: number;
  json?: T;
  signin?: string;
  reconnect?: string;
  unconnected?: boolean;
  /** The connected instance, from {kind: "instance", action: "get"}. */
  url?: string | null;
  empty?: boolean;
  exhausted?: boolean;
  stale?: boolean;
  absent?: boolean;
  error?: string;
}

export interface TabStatus extends Reply {
  host?: string;
  adapter?: string | null;
  form?: boolean;
  busy?: boolean;
  filled?: boolean;
  submission?: string | null;
  title?: string;
  onBoard?: boolean | null;
  started?: boolean;
  shown?: boolean;
}

export interface ActiveTab { id?: number; url?: string; title?: string }

export interface PopupBridge {
  send<T = unknown>(msg: Record<string, unknown>): Promise<Reply<T> & TabStatus>;
  activeTab(): Promise<ActiveTab | null>;
  shortcuts(): Promise<{ name: string; shortcut: string }[]>;
  openTab(url: string): void;
  /** The extension's connection page (options.html). */
  openOptions(): void;
  close(): void;
  theme(): Promise<"light" | "dark" | null>;
}

type Load<T> = { state: "loading" } | { state: "error"; reply: Reply } | { state: "ready"; value: T };

function Kbd({ keys }: { keys: string | undefined }) {
  if (!keys) return null;
  return <kbd aria-hidden="true">{keys}</kbd>;
}

function hostOf(url: string | undefined): string {
  try { return url ? new URL(url).hostname : ""; } catch { return ""; }
}

function TabCard({ tab, status, bridge, shortcut }: { tab: ActiveTab | null; status: Load<TabStatus>; bridge: PopupBridge; shortcut?: string }) {
  const [note, setNote] = useState("");
  const host = hostOf(tab?.url);
  const act = async (action: "autofill" | "show") => {
    const res = await bridge.send({ kind: "tab", action, tabId: tab?.id });
    if (action === "autofill" && !res.started) {
      setNote(res.busy ? "Autofill is already running on this page." : res.submission ? "This application was already submitted." : "Autofill is not available on this page yet. Open the application form first.");
      return;
    }
    bridge.close();
  };
  let body: React.ReactNode;
  if (!tab?.url || !/^https:\/\//.test(tab.url)) {
    body = <><h4>No application open</h4><p>Open a job application and Job Tracker fills it from your profile, saved answers and drafts.</p></>;
  } else if (status.state === "loading") {
    body = <p role="status">Checking this page…</p>;
  } else if (status.state === "error" || !status.value.ok) {
    body = <><h4>Not a form Job Tracker fills</h4><p>{host} is not one of the application sites this build knows. Open the posting's application on its ATS, or report the site so a reader can be added.</p></>;
  } else {
    const s = status.value;
    const where = s.onBoard === true ? "On your board" : s.onBoard === false ? "Not on your board" : "";
    const title = <div className="application-title">{s.title || tab.title || host}</div>;
    const meta = <span className="muted">{[s.host, where].filter(Boolean).join(" · ")}</span>;
    if (s.submission === "recorded") {
      body = <>{title}{meta}<p className="good">Submitted and saved to your board.</p></>;
    } else if (s.submission) {
      body = <>{title}{meta}<p>A submission is being tracked here. The panel on the page has its status.</p>
        <button id="jt-popup-show" onClick={() => act("show")}>Show the panel</button></>;
    } else if (!s.form) {
      body = <>{title}{meta}<p>Job Tracker fills applications on this site. Open the application form and the panel appears.</p></>;
    } else if (s.busy) {
      body = <>{title}{meta}<p role="status">Autofill is running on this page.</p>
        <button id="jt-popup-show" onClick={() => act("show")}>Show the panel</button></>;
    } else {
      body = <>{title}{meta}
        {s.filled && <p>Filled. Check your answers in the panel before you press the form's own Submit.</p>}
        <button id="jt-popup-autofill" className="primary" onClick={() => act("autofill")}>
          <span>{s.filled ? "Fill remaining blanks" : "Autofill this page"}</span><Kbd keys={shortcut} />
        </button>
        <button id="jt-popup-show" onClick={() => act("show")}>Show the panel</button></>;
    }
  }
  return <section className="application-context" aria-label="This page">
    <span className="eyebrow">This page</span>
    {body}
    {note && <p className="notice" role="status">{note}</p>}
  </section>;
}

function QueueRow({ job, opened, labels, onOpen, onHide }: { job: QueuedPosting; opened: boolean; labels: Record<string, string>; onOpen: (job: QueuedPosting, newTab: boolean) => void; onHide: (job: QueuedPosting) => void }) {
  const name = job.title || "Untitled posting";
  const pay = formatPay(job);
  const facts = [job.company, labels[job.ats] || job.ats, formatPlaces(job.locations)].filter(Boolean).join(" · ");
  const age = job.date_posted ? `Posted ${formatAge(job.date_posted)}` : `Found ${formatAge(job.added_at)}`;
  return <li className="queue-row">
    <a className="queue-job" href={job.url} onClick={(e) => { e.preventDefault(); onOpen(job, e.metaKey || e.ctrlKey || e.button === 1); }}
      onAuxClick={(e) => { if (e.button === 1) { e.preventDefault(); onOpen(job, true); } }}>
      <span className="field-label">{name}</span>
      <span className="field-value">{facts}</span>
      <span className="queue-facts">{pay && <span className="pay">{pay}</span>}<span>{age}</span></span>
    </a>
    {opened && <span className="tag">Opened</span>}
    <button className="quiet" aria-label={`Hide ${name} from your board`} title="Hide from your board" onClick={() => onHide(job)}>Hide</button>
  </li>;
}

function Queue({ bridge, tab, labels, shortcut }: { bridge: PopupBridge; tab: ActiveTab | null; labels: Record<string, string>; shortcut?: string }) {
  const [page, setPage] = useState<Load<QueuePage>>({ state: "loading" });
  const [opened, setOpened] = useState<Set<number>>(new Set());
  const [more, setMore] = useState<"idle" | "loading" | "error">("idle");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setPage({ state: "loading" });
    const [res, seen] = await Promise.all([
      bridge.send<QueuePage>({ kind: "queue", action: "page" }),
      bridge.send<number[]>({ kind: "queue", action: "opened" }),
    ]);
    if (seen.ok && Array.isArray(seen.json)) setOpened(new Set(seen.json));
    setPage(res.ok && res.json ? { state: "ready", value: res.json } : { state: "error", reply: res });
  }, [bridge]);
  useEffect(() => { void load(); }, [load]);

  const loadMore = async () => {
    if (page.state !== "ready") return;
    setMore("loading");
    const res = await bridge.send<QueuePage>({ kind: "queue", action: "page", after: page.value.page_info.end_cursor });
    if (!res.ok || !res.json) { setMore("error"); return; }
    const next = res.json;
    setMore("idle");
    setPage({ state: "ready", value: { ...next, nodes: [...page.value.nodes, ...next.nodes] } });
  };
  const openNext = async () => {
    setBusy(true);
    const res = await bridge.send({ kind: "queue", action: "next", tabId: tab?.id, tabUrl: tab?.url });
    setBusy(false);
    if (res.ok) bridge.close();
    else setNote(queueMiss(res));
  };
  const open = async (job: QueuedPosting, newTab: boolean) => {
    const res = await bridge.send({ kind: "queue", action: "open", job, tabId: tab?.id, newTab });
    if (!res.ok) { setNote("Could not open that posting."); return; }
    setOpened(new Set([...opened, job.job_id]));
    if (!newTab) bridge.close();
  };
  const hide = async (job: QueuedPosting) => {
    const res = await bridge.send({ kind: "queue", action: "hide", jobId: job.job_id });
    if (!res.ok) { setNote(`Could not hide ${job.title || "that posting"}. ${res.reconnect ? "Reconnect the extension to Job Tracker first." : res.signin ? "Sign in to Job Tracker first." : "Try again."}`); return; }
    if (page.state === "ready") {
      setPage({ state: "ready", value: { ...page.value, total_count: Math.max(0, page.value.total_count - 1), nodes: page.value.nodes.filter((n) => n.job_id !== job.job_id) } });
    }
    setNote(`Hidden from your board: ${job.title || "posting"}.`);
  };
  const restart = async () => { await bridge.send({ kind: "queue", action: "restart" }); setOpened(new Set()); setNote(""); };

  let body: React.ReactNode;
  if (page.state === "loading") {
    body = <p role="status" className="muted">Reading your apply queue…</p>;
  } else if (page.state === "error") {
    body = page.reply.reconnect
      ? <div className="notice" role="alert"><p>Your Job Tracker no longer accepts this extension's access token. It was revoked or has expired.</p><button id="jt-popup-reconnect" onClick={() => (pairsByHand(page.reply.reconnect) ? bridge.openOptions() : bridge.openTab(page.reply.reconnect!))}>Reconnect</button></div>
      : page.reply.signin
      ? <div className="notice" role="alert"><p>Your Job Tracker session has ended. Sign in, then reopen this popup.</p><button id="jt-popup-signin" onClick={() => bridge.openTab(page.reply.signin!)}>Sign in to Job Tracker</button></div>
      : <div className="notice" role="alert"><p>Could not read your apply queue{page.reply.status ? ` (${page.reply.status})` : ""}. Your board is unchanged.</p><button onClick={load}>Try again</button></div>;
  } else if (!page.value.nodes.length) {
    body = <p className="review-empty">Nothing to apply to right now: every open posting on your board that Job Tracker can fill has an application, or is hidden.</p>;
  } else {
    const { nodes, page_info: info } = page.value;
    const allOpened = nodes.every((n) => opened.has(n.job_id)) && !info.has_next_page;
    body = <>
      <button id="jt-queue-next" className="primary" disabled={busy} onClick={openNext}>
        <span>{allOpened ? "Every job opened this session" : "Open the next job"}</span><Kbd keys={shortcut} />
      </button>
      {allOpened && <button onClick={restart}>Start the queue over</button>}
      <ul className="queue-list" aria-label="Postings to apply to">
        {nodes.map((job) => <QueueRow key={job.job_id} job={job} opened={opened.has(job.job_id)} labels={labels} onOpen={open} onHide={hide} />)}
      </ul>
      {info.has_next_page && <button id="jt-queue-more" disabled={more === "loading"} onClick={loadMore}>{more === "loading" ? "Loading…" : "Show more"}</button>}
      {more === "error" && <p className="warn" role="alert">Could not load more. Try again.</p>}
    </>;
  }
  return <section className="workspace queue" aria-labelledby="jt-queue-title">
    <div className="review-heading">
      <h4 id="jt-queue-title">Apply queue</h4>
      {page.state === "ready" && <span className="count" aria-label={`${page.value.total_count} postings`}>{page.value.total_count}</span>}
    </div>
    <p className="muted">Open postings on your board you have not applied to, on sites Job Tracker fills. Newest first.</p>
    {note && <p className="notice" role="status">{note}</p>}
    {body}
  </section>;
}

// Before the extension is connected to a Job Tracker there is nothing to
// read: the popup says how to connect instead of failing every read.
function ConnectCard({ bridge }: { bridge: PopupBridge }) {
  return <section className="application-context" aria-label="Connect">
    <span className="eyebrow">Not connected</span>
    <h4>Connect to your Job Tracker</h4>
    <p>Open your Job Tracker's <strong>Set up the extension</strong> page and choose Pair, or pair by hand with its address and an access token.</p>
    <button id="jt-popup-connect" className="primary" onClick={() => bridge.openOptions()}>Connect to Job Tracker</button>
  </section>;
}

export function Popup({ bridge, labels }: { bridge: PopupBridge; labels: Record<string, string> }) {
  const [instance, setInstance] = useState<Load<string | null>>({ state: "loading" });
  const [tab, setTab] = useState<ActiveTab | null>(null);
  const [status, setStatus] = useState<Load<TabStatus>>({ state: "loading" });
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [theme, setTheme] = useState<"light" | "dark" | null>(null);
  useEffect(() => {
    void (async () => {
      const [savedTheme, connection] = await Promise.all([bridge.theme(), bridge.send({ kind: "instance", action: "get" })]);
      setTheme(savedTheme);
      const url = connection.ok && typeof connection.url === "string" ? connection.url : null;
      setInstance({ state: "ready", value: url });
      if (!url) return;
      const shortcuts = await bridge.shortcuts();
      setKeys(Object.fromEntries(shortcuts.filter((s) => s.shortcut).map((s) => [s.name, s.shortcut])));
      const active = await bridge.activeTab();
      setTab(active);
      if (!active?.id || !active.url || !/^https:\/\//.test(active.url)) { setStatus({ state: "ready", value: { ok: false } }); return; }
      const res = await bridge.send({ kind: "tab", action: "status", tabId: active.id });
      setStatus({ state: "ready", value: res });
    })();
  }, [bridge]);
  const url = instance.state === "ready" ? instance.value : null;
  return <div id="jt-apply" className="popup" data-jt-theme={theme || undefined}>
    <div className="head">
      <div className="brand"><span className="brand-mark" aria-hidden="true">↗</span><div><h3>Job Tracker</h3><span className="eyebrow">Apply assistant</span></div></div>
      {url && <a className="head-link" href={url} onClick={(e) => { e.preventDefault(); bridge.openTab(url); }}>Open board</a>}
    </div>
    <div className="body">
      {instance.state === "loading" ? <p role="status" className="muted">Reading your connection…</p>
        : !url ? <ConnectCard bridge={bridge} />
        : <>
          <TabCard tab={tab} status={status} bridge={bridge} shortcut={keys["autofill-page"]} />
          <Queue bridge={bridge} tab={tab} labels={labels} shortcut={keys["open-next-job"]} />
          <div className="panel-footer">
            <span className="muted">{keys._execute_action ? <>Open this popup with <kbd>{keys._execute_action}</kbd></> : "Set keyboard shortcuts for the queue and Autofill"}</span>
            <button className="quiet" onClick={() => bridge.openTab("chrome://extensions/shortcuts")}>Shortcuts</button>
          </div>
          <div className="panel-footer">
            <span className="muted" id="jt-popup-instance">Connected to {new URL(url).host}</span>
            <button className="quiet" onClick={() => bridge.openOptions()} aria-describedby="jt-popup-instance">Change</button>
          </div>
        </>}
    </div>
  </div>;
}

export function mountPopup(node: HTMLElement, bridge: PopupBridge, labels: Record<string, string>): void {
  createRoot(node).render(<Popup bridge={bridge} labels={labels} />);
}
