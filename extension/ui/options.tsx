import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { DIRECT_API, instanceHeaders, instanceUrl, originPattern, setupPage, unencrypted, validToken } from "../background/instance.js";

// The extension's connection page (options.html). It does two things:
//
// - Opened by a setup page's Pair request (`?pairing=<id>`), it asks the
//   person to confirm the instance before anything is stored; their click is
//   also the gesture Chrome needs to grant the host permission
//   (background/connection.js).
// - Opened from the popup or chrome://extensions, it shows the connection and
//   pairs by hand: the instance's address, an access token created on that
//   instance, and the headers an authenticating proxy in front of it needs.
//   It never asks for a password.

export interface OptionsBridge {
  params: { pairing: string | null };
  /** A {kind: "instance"} message to the background worker. */
  send(message: Record<string, unknown>): Promise<{ ok: boolean; error?: string; url?: string | null; paired?: boolean; api?: string | null; preset?: string | null; headers?: Record<string, string> }>;
  /** chrome.permissions.request for one origin pattern. */
  requestPermission(pattern: string): Promise<boolean>;
  openTab(url: string): void;
  close(): void;
  theme(): Promise<"light" | "dark" | null>;
}

type Row = { name: string; value: string };
const hostOf = (url: string) => new URL(url).host;
const rowsOf = (headers: Record<string, string> | undefined): Row[] => Object.entries(headers || {}).map(([name, value]) => ({ name, value }));
const NO_ROWS: Row[] = [];
const sameOrigin = (a: string, b: string | null) => {
  try {
    return !!b && new URL(a).origin === new URL(b).origin;
  } catch {
    return false;
  }
};

function HeaderRows({ rows, onChange }: { rows: Row[]; onChange: (rows: Row[]) => void }) {
  const set = (i: number, patch: Partial<Row>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return <details className="field-section connect-headers" open={rows.length > 0 || undefined}>
    <summary>Headers this instance needs <span className="count">{rows.length}</span></summary>
    <p className="muted">Only for a Job Tracker behind an authenticating proxy, such as Cloudflare Access (CF-Access-Client-Id and CF-Access-Client-Secret). Sent with every request to it.</p>
    {rows.map((row, i) => <div className="header-row" key={i}>
      <input aria-label={`Header ${i + 1} name`} placeholder="Name" spellCheck={false} value={row.name} onChange={(e) => set(i, { name: e.target.value })} />
      <input aria-label={`Header ${i + 1} value`} placeholder="Value" spellCheck={false} type="password" value={row.value} onChange={(e) => set(i, { value: e.target.value })} />
      <button type="button" className="quiet" aria-label={`Remove header ${i + 1}`} onClick={() => onChange(rows.filter((_, j) => j !== i))}>Remove</button>
    </div>)}
    <button type="button" onClick={() => onChange([...rows, { name: "", value: "" }])}>Add a header</button>
  </details>;
}

// The host permission comes first: Chrome grants it only during a click.
async function grant(bridge: OptionsBridge, url: string): Promise<string | null> {
  if (await bridge.requestPermission(originPattern(url))) return null;
  return `Chrome did not allow the extension to reach ${new URL(url).hostname}, so nothing changed. Try again and choose Allow.`;
}

function Confirm({ bridge, id }: { bridge: OptionsBridge; id: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    void bridge.send({ action: "pending", id }).then((res) => (res.ok && res.url ? setUrl(res.url) : setError(res.error || "This request has expired.")));
    void bridge.send({ action: "get" }).then((res) => setCurrent(res.ok ? res.url ?? null : null));
  }, [bridge, id]);
  if (!url) return <div className="connect-confirm">{error ? <p className="warn" role="alert">{error}</p> : <p className="muted" role="status">Reading the request…</p>}</div>;
  const host = hostOf(url);
  const pair = async () => {
    setBusy(true);
    setError("");
    try {
      const refused = await grant(bridge, url);
      if (refused) { setError(refused); return; }
      const res = await bridge.send({ action: "confirm", id, headers: rows.map((r) => [r.name, r.value]) });
      if (!res.ok) { setError(res.error || "Could not pair. Nothing changed."); return; }
      // The setup page shows the pairing; this window is done.
      bridge.close();
    } catch {
      setError("Could not reach the extension's background worker. Nothing changed; try again.");
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => { await bridge.send({ action: "decline", id }); bridge.close(); };
  return <div className="connect-confirm">
    <h4>Pair with {host}?</h4>
    <p className="connect-url"><code>{url}</code></p>
    <p>The extension will read your profile, saved answers and drafts from this Job Tracker, and send it the forms you fill, the applications you submit and the pages you report. Pair only with a Job Tracker you use.</p>
    {unencrypted(url) && <p className="notice warn" role="note">{host} is not served over HTTPS. Your access token and what the extension sends cross your network unencrypted.</p>}
    {current && current !== url && <p className="notice" role="note">This replaces the connection to {hostOf(current)}. A page report still waiting to send goes to {hostOf(current)}.</p>}
    <HeaderRows rows={rows} onChange={setRows} />
    {error && <p className="warn" role="alert">{error}</p>}
    <div className="connect-actions">
      <button id="jt-pair" className="primary" disabled={busy} onClick={pair}>{busy ? "Pairing…" : "Pair"}</button>
      <button onClick={cancel} disabled={busy}>Cancel</button>
    </div>
  </div>;
}

function Manual({ bridge }: { bridge: OptionsBridge }) {
  const [state, setState] = useState<{ url: string | null; paired: boolean; api: string | null; preset: string | null } | null>(null);
  const [address, setAddress] = useState("");
  const [token, setToken] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  // The current connection's headers, which belong to its origin.
  const [saved, setSaved] = useState<Row[]>(NO_ROWS);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const load = async () => {
    const res = await bridge.send({ action: "get" });
    const next = { url: res.url ?? null, paired: !!res.paired, api: res.api ?? null, preset: res.preset ?? null };
    const own = rowsOf(res.headers);
    setState(next);
    setAddress(next.url || "");
    setSaved(own);
    setRows(own);
  };
  // Headers are an authenticating proxy's secrets for one origin. Pairing
  // another address starts without the current connection's, so they are
  // never sent to a host they were not made for; headers typed here stay.
  const changeAddress = (value: string) => {
    setAddress(value);
    const ours = state?.url ? sameOrigin(value, state.url) || instanceUrl(value) === null : false;
    setRows((current) => (current === saved || current === NO_ROWS ? (ours ? saved : NO_ROWS) : current));
  };
  useEffect(() => { void load(); }, [bridge]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNote("");
    const url = instanceUrl(address);
    if (!url) { setError("Enter the full address you open Job Tracker at, starting with https:// (or http:// on your own network)."); return; }
    if (!validToken(token.trim())) { setError("Paste the access token you created on that Job Tracker's Set up the extension page."); return; }
    const headers = instanceHeaders(rows.map((r) => [r.name, r.value]));
    if (headers.error) { setError(headers.error); return; }
    setBusy(true);
    let res;
    try {
      const refused = await grant(bridge, url);
      if (refused) { setError(refused); return; }
      res = await bridge.send({ action: "connect", url, token: token.trim(), headers: headers.headers });
    } catch {
      setError("Could not reach the extension's background worker. Nothing changed; try again.");
      return;
    } finally {
      setBusy(false);
    }
    if (!res.ok) { setError(res.error || "Could not pair. Nothing changed."); return; }
    setToken("");
    setNote(`Paired with ${hostOf(url)}.`);
    await load();
  };
  const forget = async () => {
    setError("");
    setNote("");
    const res = await bridge.send({ action: "forget" });
    if (!res.ok) { setError(res.error || "Could not disconnect."); return; }
    setNote("Disconnected. Revoke the token on your Job Tracker's Set up the extension page too.");
    await load();
  };

  if (!state) return <p className="muted" role="status">Reading your connection…</p>;
  return <>
    <section className="application-context" aria-label="Connection">
      <span className="eyebrow">Connection</span>
      {state.url
        ? <>
          <h4>{state.paired ? `Paired with ${hostOf(state.url)}` : `Using ${hostOf(state.url)}`}</h4>
          <p className="connect-url"><code>{state.url}</code></p>
          {!state.paired && <p className="muted">This build was made for {hostOf(state.url)} and uses your session on that site. Pair it with an access token to stop depending on that session.</p>}
          <div className="connect-actions">
            {/* An API paired directly serves no setup page. */}
            {state.api !== DIRECT_API && <button onClick={() => bridge.openTab(setupPage(state.url!))}>Open its Set up the extension page</button>}
            {state.paired && <button onClick={forget}>Disconnect</button>}
          </div>
        </>
        : <><h4>Not connected</h4><p>Open your Job Tracker's <strong>Set up the extension</strong> page and choose Pair, or enter its address and an access token here.</p></>}
    </section>
    {note && <p className="good" role="status">{note}</p>}
    <form onSubmit={submit} className="connect-form" aria-label="Pair by hand" noValidate>
      <h4>{state.paired ? "Pair with another Job Tracker" : "Pair by hand"}</h4>
      <label htmlFor="jt-instance-url" className="field-label">Job Tracker address</label>
      <input id="jt-instance-url" type="url" inputMode="url" autoComplete="url" spellCheck={false} placeholder="https://jobs.example.com"
        value={address} onChange={(e) => changeAddress(e.target.value)} />
      <label htmlFor="jt-instance-token" className="field-label">Access token</label>
      <input id="jt-instance-token" type="password" autoComplete="off" spellCheck={false}
        value={token} onChange={(e) => setToken(e.target.value)} aria-describedby="jt-token-help" />
      <p id="jt-token-help" className="muted">Create one on your Job Tracker's Set up the extension page, named for this browser. You can revoke it there at any time.</p>
      <HeaderRows rows={rows} onChange={setRows} />
      {error && <p className="warn" role="alert">{error}</p>}
      <div className="connect-actions"><button type="submit" className="primary" disabled={busy}>{busy ? "Pairing…" : "Pair"}</button></div>
    </form>
  </>;
}

export function OptionsPage({ bridge }: { bridge: OptionsBridge }) {
  const [theme, setTheme] = useState<"light" | "dark" | null>(null);
  useEffect(() => { void bridge.theme().then(setTheme); }, [bridge]);
  return <div id="jt-apply" className="popup connect-page" data-jt-theme={theme || undefined}>
    <div className="head">
      <div className="brand"><span className="brand-mark" aria-hidden="true">↗</span><div><h3>Job Tracker</h3><span className="eyebrow">Apply assistant</span></div></div>
    </div>
    <main className="body">{bridge.params.pairing ? <Confirm bridge={bridge} id={bridge.params.pairing} /> : <Manual bridge={bridge} />}</main>
  </div>;
}

export function mountOptions(node: HTMLElement, bridge: OptionsBridge): void {
  createRoot(node).render(<OptionsPage bridge={bridge} />);
}
