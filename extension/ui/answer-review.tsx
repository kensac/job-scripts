import React, { useEffect, useState } from "react";
import { createRoot, type Root } from "react-dom/client";

export interface ReviewField {
  key: string;
  label: string;
  kind: string;
  current: string;
  value: string;
  feedback: string;
  source: string;
  editable: boolean;
  canGenerate: boolean;
  history: { kind: string; at: string; value?: string; feedback?: string }[];
  required?: boolean;
  present?: boolean;
  saveUnconfirmed?: boolean;
  generated?: boolean;
}

export interface ReviewModel {
  fillId: number;
  fields: ReviewField[];
  state: "loading" | "ready" | "error";
  message: string;
  busy: boolean;
}

type Action = { type: "review"; action: string; key?: string; value?: string; feedback?: string };

function AnswerCard({ field, busy, emit }: { field: ReviewField; busy: boolean; emit: (action: Action) => void }) {
  const [value, setValue] = useState(field.value);
  const [feedback, setFeedback] = useState(field.feedback);
  const [copied, setCopied] = useState("");
  useEffect(() => { setValue(field.value); setFeedback(field.feedback); }, [field.value, field.feedback]);
  const action = (name: string) => emit({ type: "review", action: name, key: field.key, value, feedback });
  return <article className="answer-card">
    <div className="answer-heading"><h5>{field.label}</h5><span className="tag">{field.current.trim() ? field.source : "Unanswered"}</span></div>
    <p className="current-answer"><span>On the form</span>{field.current || "No answer yet"}</p>
    <div className="answer-actions"><button onClick={() => action("locate")}>Find on page</button></div>
    {field.editable ? <details className="answer-editor"><summary>Edit or improve answer</summary>
      <label>Answer<textarea disabled={busy} aria-label={`Answer for ${field.label}`} maxLength={20000} value={value} onChange={e => setValue(e.target.value)} /></label>
      <div className="answer-actions">
        <button disabled={busy} onClick={() => action("apply")}>Apply this answer</button>
        <button disabled={busy} onClick={() => action("refill")}>Refill saved answer</button>
        <button onClick={async () => { try { await navigator.clipboard.writeText(value); setCopied("Copied"); } catch { setCopied("Select the answer and copy it manually."); } }}>Copy</button>
      </div>
      {copied && <p role="status">{copied}</p>}
      <label>Suggestions for this answer<textarea disabled={busy} aria-label={`Suggestions for ${field.label}`} maxLength={4000} rows={2} value={feedback} onChange={e => setFeedback(e.target.value)} placeholder="For example: focus on my backend project and keep it shorter." /></label>
      <p>Saved with this application. Generating a new draft uses your AI allowance and does not change the form.</p>
      <div className="answer-actions"><button disabled={busy} onClick={() => action("save")}>Save draft & suggestions</button>
        {field.canGenerate && <button disabled={busy} onClick={() => action("generate")}>Generate new draft</button>}</div>
      {!!field.history.length && <details className="answer-history"><summary>Answer history ({field.history.length})</summary>{field.history.slice().reverse().map((item, index) => <div key={index}>
        <p>{item.kind === "generated" ? "Generated draft" : "Saved edit"} · {new Date(item.at).toLocaleString()}</p><p>{item.value}</p>{item.feedback && <p>Suggestions: {item.feedback}</p>}
      </div>)}</details>}
    </details> : <p>Complete this control on the form. Files, dates and repeated sections need direct review.</p>}
  </article>;
}

// What stands between this page and the form's own Submit, grouped by what
// the person has to do: a required blank, a file to attach, a model answer to
// read, a save the form did not confirm, an optional blank. "Looks right"
// clears a model answer from the list for this fill; nothing is sent.
const GROUPS: { id: string; title: string; status: string; test: (f: ReviewField) => boolean }[] = [
  { id: "required", title: "Required and blank", status: "Required", test: f => !f.current.trim() && !!f.required && f.kind !== "file" },
  { id: "files", title: "Files to attach", status: "Attach file", test: f => !f.current.trim() && f.kind === "file" },
  { id: "generated", title: "AI answers to check", status: "Check answer", test: f => !!f.current.trim() && !!f.generated && !f.saveUnconfirmed },
  { id: "unconfirmed", title: "Saves to confirm", status: "Save unconfirmed", test: f => !!f.current.trim() && !!f.saveUnconfirmed },
  { id: "optional", title: "Optional and blank", status: "Unanswered", test: f => !f.current.trim() && !f.required && f.kind !== "file" },
];

function Checklist({ model, emit }: { model: ReviewModel; emit: (action: Action) => void }) {
  const [checked, setChecked] = useState<{ fillId: number; keys: Set<string> }>({ fillId: model.fillId, keys: new Set() });
  const seen = checked.fillId === model.fillId ? checked.keys : new Set<string>();
  const onPage = model.fields.filter(field => field.present !== false);
  const groups = GROUPS.map(group => ({ ...group, items: onPage.filter(f => group.test(f) && !(group.id === "generated" && seen.has(f.key))) }));
  const open = groups.reduce((n, g) => n + g.items.length, 0);
  const answered = onPage.filter(f => f.current.trim()).length;
  const blocking = groups[0]!.items.length + groups[1]!.items.length;
  return <section className="remaining-fields" aria-label="Fields needing attention">
    <div className="review-heading"><h4>Before you submit</h4><span className="count" aria-label={`${open} to do`}>{open}</span></div>
    <div className="fill-progress">
      <progress max={onPage.length || 1} value={answered} aria-label="Fields answered" />
      <span>{answered} of {onPage.length} answered{blocking ? ` · ${blocking} still needed` : ""}</span>
    </div>
    {open ? <>
      <p>Choose a field to go straight to it on the form.</p>
      {groups.filter(g => g.items.length).map(group => <div className={`check-group ${group.id}`} key={group.id} role="group" aria-label={group.title}>
        <h5>{group.title} <span className="count">{group.items.length}</span></h5>
        <ul>{group.items.map(field => <li key={field.key}>
          <button disabled={model.busy} onClick={() => emit({ type: "review", action: "locate", key: field.key })}>
            <span>{field.label}</span><small>{group.status}</small>
          </button>
          {group.id === "generated" && <button className="quiet" aria-label={`${field.label} looks right`}
            onClick={() => setChecked({ fillId: model.fillId, keys: new Set([...seen, field.key]) })}>Looks right</button>}
        </li>)}</ul>
      </div>)}
    </> : <p className="good">Every field on this page has an answer you have seen. Check the form, then press its own Submit.</p>}
    <p className="muted">After confirmed submission, short answers and choices you changed can be reused for the same question. Long answers and files stay with this application.</p>
  </section>;
}

// Whether the person opened the filled list, by fill: a repaint (a refill,
// a retried save) remounts the review and must not fold it back up.
const filledOpen = new Set<number>();

function AnswerReview({ model, emit }: { model: ReviewModel; emit: (action: Action) => void }) {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [open, setOpen] = useState(filledOpen.has(model.fillId));
  const shown = model.fields.filter(field => (status !== "blank" || !field.current.trim()) &&
    `${field.label} ${field.current} ${field.source}`.toLowerCase().includes(query.toLowerCase()));
  const filledCount = model.fields.filter(field => field.present !== false && field.current.trim()).length;
  const toggle = (next: boolean) => {
    if (next) filledOpen.add(model.fillId); else filledOpen.delete(model.fillId);
    setOpen(next);
  };
  // What needs the person leads; everything that filled is one line that
  // opens on request (the review used to list every card first, and a
  // 40-field form buried the three that mattered).
  return <section className="answer-review" aria-label="Application answers">
    <Checklist model={model} emit={emit} />
    {model.message && <p className="notice" role={model.state === "error" ? "alert" : "status"}>{model.message}</p>}
    {model.state === "loading" ? <p role="status" className="muted">Loading saved drafts and suggestions…</p> : model.state === "error" ?
      <button onClick={() => emit({ type: "review", action: "reload" })}>Retry loading answers</button> :
      <details className="filled-list" open={open} onToggle={e => toggle(e.currentTarget.open)}>
        <summary><span className="filled-count">{filledCount} filled</span><span className="muted">Review or edit any answer</span></summary>
        <div className="review-tools"><input type="search" aria-label="Search application answers" placeholder="Search questions or answers" value={query} onChange={e => setQuery(e.target.value)} />
          <select aria-label="Filter application answers" value={status} onChange={e => setStatus(e.target.value)}><option value="all">All fields</option><option value="blank">Unanswered</option></select></div>
        <div className="filled-meta"><p className="muted">Showing {shown.length} of {model.fields.length} fields</p>
          <button className="quiet" disabled={model.busy} onClick={() => emit({ type: "review", action: "reload" })}>Reload saved answers</button></div>
        {!shown.length && <p className="review-empty">{model.fields.length ? "No fields match your search." : "No fields detected on this page."}</p>}
        {model.fields.map(field => <div key={`${model.fillId}:${field.key}`} hidden={!shown.includes(field)}><AnswerCard field={field} busy={model.busy} emit={emit} /></div>)}
      </details>}
  </section>;
}

export function mountAnswerReview(node: HTMLElement, emit: (action: Action) => void): { render: (model: ReviewModel) => void; unmount: () => void } {
  const root: Root = createRoot(node);
  return { render: model => root.render(<AnswerReview model={model} emit={emit} />), unmount: () => root.unmount() };
}
