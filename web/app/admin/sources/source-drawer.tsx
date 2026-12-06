'use client'

import { useCallback, useEffect, useState } from 'react'
import { DownloadCloud, Save, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import type {
  AdminSource,
  PatternPreview,
  ScreenedPosting,
} from '@/app/admin/lib/api'
import {
  Btn,
  ConfirmBtn,
  Drawer,
  Input,
  LabeledField,
  Notice,
  Prose,
  quietLink,
  SectionLabel,
  Skeleton,
  SubLine,
  SwitchRow,
  Tag,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import {
  type DeleteBlocked,
  intervalLabel,
  type LastPull,
  op,
  opUnavailable,
  PULL_INFLIGHT,
  type SourceFields,
} from './source-ops'
import { BASE_PATH } from '@/lib/base-path'

/** Editing is an explicit mode: the drawer is where inputs look like inputs. */
export function SourceDrawer({
  source,
  lastPull,
  armOffConfirm,
  busy,
  hasIntervals,
  onClose,
  onSave,
  onPull,
  onToggleActive,
  deleteBlocked,
  onDelete,
  onDismissBlocked,
}: {
  /** null = closed; a source = edit; 'new' = create. */
  source: AdminSource | 'new' | null
  /** Open with the off-confirm already armed: the row switch routes a
   *  subscribed board's off-flip here, and opening cold discarded the
   *  gesture (the person had to find and flip the switch again). */
  armOffConfirm?: boolean
  lastPull?: LastPull
  busy: boolean
  /** True once any loaded row carries ingest_interval_hours: the editor
   *  for it must never render against an API that would drop the write. */
  hasIntervals: boolean
  onClose: () => void
  onSave: (name: string, patch: SourceFields, isNew: boolean) => void
  onPull: (name: string) => void
  onToggleActive: (source: AdminSource, active: boolean) => void
  deleteBlocked: DeleteBlocked | null
  onDelete: (name: string, force: boolean) => void
  onDismissBlocked: () => void
}) {
  const isNew = source === 'new'
  const src = isNew || source === null ? null : source
  // The server's word on a pull in flight for this board (job-scripts
  // #403); absent on an older API, so nothing is disabled there.
  const pulling = Boolean(src?.task && PULL_INFLIGHT.has(src.task.status))
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [url, setUrl] = useState('')
  const [company, setCompany] = useState('')
  const [titlePattern, setTitlePattern] = useState('')
  // The pattern as saved, which the dirty check compares against. The
  // list row carries it on an older API; a newer one serves it only on
  // the row read (GET /admin/sources/{name}), so it arrives a beat after
  // the drawer opens and the field waits for it rather than showing an
  // empty pattern that a Save would then write.
  const [savedPattern, setSavedPattern] = useState('')
  const [patternLoading, setPatternLoading] = useState(false)
  const [intervalDraft, setIntervalDraft] = useState('')
  // Deactivating a source people subscribe to gets an inline confirm step.
  const [confirmOff, setConfirmOff] = useState(false)
  // Pattern intelligence (#323). `currentStats` judges the SAVED pattern
  // against every title the board has listed, `preview` judges the draft;
  // `previewFor` records which draft, so an edited draft must be
  // previewed again before it can be saved. `previewMissing` = the
  // endpoint is not deployed, and everything here hides.
  const [currentStats, setCurrentStats] = useState<PatternPreview | null>(null)
  const [preview, setPreview] = useState<PatternPreview | null>(null)
  const [previewFor, setPreviewFor] = useState<string | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewMissing, setPreviewMissing] = useState(false)
  const [screened, setScreened] = useState<{
    rows: ScreenedPosting[]
    total: number
    has_more: boolean
  } | null>(null)
  const [screenedOpen, setScreenedOpen] = useState(false)
  const [screenedFailed, setScreenedFailed] = useState(false)

  // Keyed on the source's NAME, not object identity: an optimistic field
  // update (toggleActive's echo into the open drawer) builds a new object
  // for the SAME source, and identity-keyed deps reset every unsaved
  // draft -- an edited title pattern died to a flip of the row switch.
  const srcKey = src?.name ?? null
  useEffect(() => {
    setName(src?.name ?? '')
    setDescription(src?.description ?? '')
    setUrl(src?.listings_url ?? '')
    setCompany(src?.company ?? '')
    const listed =
      src && 'title_pattern' in src ? (src.title_pattern ?? '') : null
    setTitlePattern(listed ?? '')
    setSavedPattern(listed ?? '')
    setPatternLoading(listed === null && Boolean(src?.name))
    setIntervalDraft(capDraft(src))
    setConfirmOff(Boolean(armOffConfirm))
    setCurrentStats(null)
    setPreview(null)
    setPreviewFor(null)
    setPreviewMissing(false)
    setScreened(null)
    setScreenedOpen(false)
    setScreenedFailed(false)
    // What the saved pattern is costing, judged server-side against every
    // title the board has listed. The suspicion, measured: patterns
    // admit 6,546 of 69,912 fetched across the company boards.
    const judge = (pattern: string) =>
      op({ op: 'pattern_preview', name: src?.name, title_pattern: pattern })
        .then((d) => setCurrentStats(d as PatternPreview))
        .catch((e: Error) => {
          // Any unavailability lifts the preview gate, not just the
          // deliberate 404: a 500 or a network drop surfaces here too,
          // and a Save gated on a preview that cannot run is a lock, not
          // a safeguard. Only a real refusal (a 400 carrying the regex
          // engine's own sentence) keeps the gate.
          if (opUnavailable(e)) {
            setPreviewMissing(true)
          }
        })
    if (listed !== null) {
      if (src?.name && listed) void judge(listed)
    } else if (src?.name) {
      // The list stopped carrying the pattern: read the row. A 404 is a
      // deploy with neither the field on the list nor the row read, and
      // an empty pattern is then the truth the API would report.
      let stale = false
      fetch(
        `${BASE_PATH}/admin/api/admin-sources?row=${encodeURIComponent(src.name)}`,
        { cache: 'no-store' },
      )
        .then((r) => (r.ok ? r.json() : null))
        .then((row: { title_pattern?: string | null } | null) => {
          if (stale) return
          const pattern = row?.title_pattern ?? ''
          setTitlePattern(pattern)
          setSavedPattern(pattern)
          setPatternLoading(false)
          if (pattern) void judge(pattern)
        })
        .catch(() => {
          if (!stale) setPatternLoading(false)
        })
      return () => {
        stale = true
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [srcKey, isNew])

  const srcName = src?.name ?? null
  const loadScreened = useCallback(
    (offset: number) => {
      if (srcName === null) return
      setScreenedFailed(false)
      fetch(
        `${BASE_PATH}/admin/api/admin-sources?screened=${encodeURIComponent(srcName)}&offset=${offset}`,
        { cache: 'no-store' },
      )
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then(
          (d: { rows: ScreenedPosting[]; total: number; has_more: boolean }) =>
            setScreened((prev) => ({
              rows:
                offset === 0 || prev === null
                  ? (d.rows ?? [])
                  : [...prev.rows, ...(d.rows ?? [])],
              total: d.total ?? 0,
              has_more: Boolean(d.has_more),
            })),
        )
        .catch(() => {
          setScreenedFailed(true)
          toast.error('could not load the screened postings')
        })
    },
    [srcName],
  )

  const runPreview = useCallback(() => {
    if (srcName === null) return
    const candidate = titlePattern.trim()
    setPreviewBusy(true)
    op({ op: 'pattern_preview', name: srcName, title_pattern: candidate })
      .then((d) => {
        setPreview(d as PatternPreview)
        setPreviewFor(candidate)
      })
      // BAD_TITLE_PATTERN arrives as the regex engine's own complaint.
      .catch((e: Error) => {
        // Same split as the stats call: unavailability lifts the gate
        // and says so; a genuine refusal (a 400 with the regex engine's
        // complaint) keeps it and shows the sentence.
        if (opUnavailable(e)) {
          setPreviewMissing(true)
          toast.error(
            'The pattern preview is unavailable right now; saving without it.',
          )
        } else {
          toast.error(`pattern not previewed: ${e.message}`)
        }
      })
      .finally(() => setPreviewBusy(false))
  }, [srcName, titlePattern])

  const intervalCurrent = capDraft(src)
  const patternDirty =
    !isNew && !patternLoading && titlePattern.trim() !== savedPattern
  // A changed pattern must be previewed before it can be saved, so the
  // person sees what it admits and drops BEFORE the write; the gate lifts
  // where the preview endpoint is not deployed, since a gate nothing can
  // open is a lock, not a safeguard.
  const mustPreview =
    patternDirty && !previewMissing && previewFor !== titlePattern.trim()
  const dirty = isNew
    ? name.trim() !== '' && url.trim() !== ''
    : description !== (src?.description ?? '') ||
      url !== (src?.listings_url ?? '') ||
      company !== (src?.company ?? '') ||
      (!patternLoading && titlePattern !== savedPattern) ||
      (hasIntervals && intervalDraft.trim() !== intervalCurrent)

  return (
    <Drawer
      open={source !== null}
      onClose={onClose}
      title={
        <span className="flex items-center gap-2">
          <span className="font-mono text-sm text-[var(--x-ink)]">
            {isNew ? 'New source' : (src?.name ?? '')}
          </span>
          {src?.active && <Tag tone="good">active</Tag>}
        </span>
      }
    >
      <div className="space-y-4">
        {src && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[var(--x-slate)] tabular-nums">
            {src.jobs !== undefined && (
              <span>{fmtInt(src.jobs)} jobs contributed</span>
            )}
            {src.subscribers !== undefined && (
              <span>
                {src.subscribers} subscriber{src.subscribers === 1 ? '' : 's'}
              </span>
            )}
            {lastPull && (
              <span>
                last pull{' '}
                {lastPull.finished_at
                  ? fmtDateTime(lastPull.finished_at)
                  : 'in progress'}
              </span>
            )}
          </div>
        )}

        {src && (
          <SwitchRow
            checked={src.active ?? false}
            onChange={(active) => {
              if (!active && (src.subscribers ?? 0) > 0) {
                setConfirmOff(true)
                return
              }
              onToggleActive(src, active)
            }}
            label={
              src.active
                ? // Cadence-aware since #348: "hourly for everyone" was
                  // written before per-source intervals existed and stayed
                  // on screen asserting it for boards set to weekly.
                  `Pulled ${intervalLabel(src.ingest_interval_hours ?? 1)} for everyone`
                : 'Inactive; not being pulled'
            }
          />
        )}
        {confirmOff && src && (
          <Notice
            tone="danger"
            actions={
              <>
                <Btn
                  variant="outline"
                  size="sm"
                  className="text-[var(--x-danger)]"
                  onClick={() => {
                    setConfirmOff(false)
                    onToggleActive(src, false)
                  }}
                >
                  Turn off anyway
                </Btn>
                <Btn
                  variant="ghost"
                  size="sm"
                  onClick={() => setConfirmOff(false)}
                >
                  Keep on
                </Btn>
              </>
            }
          >
            {src.subscribers} user{src.subscribers === 1 ? '' : 's'} subscribe
            {src.subscribers === 1 ? 's' : ''} to this source. Turning it off
            stops new postings for them.
          </Notice>
        )}

        {isNew && (
          <LabeledField label="Name" htmlFor="src-name">
            <Input
              id="src-name"
              className="w-full font-mono"
              placeholder="short id, e.g. simplify"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </LabeledField>
        )}
        <LabeledField
          label="Description (shown to users on their Sources page)"
          htmlFor="src-desc"
        >
          <Input
            id="src-desc"
            className="w-full"
            placeholder="one-line description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </LabeledField>
        <LabeledField
          label="Listings URL (what the scraper fetches)"
          htmlFor="src-url"
        >
          <Input
            id="src-url"
            className="w-full font-mono text-xs"
            placeholder="https://…"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </LabeledField>
        <LabeledField
          label={
            <>
              Company (for a single employer&apos;s board; Lever, Ashby,
              Workday, Oracle and Workable boards never name theirs)
            </>
          }
          htmlFor="src-company"
        >
          <Input
            id="src-company"
            className="w-full"
            placeholder="leave empty for an aggregator"
            value={company}
            onChange={(e) => setCompany(e.target.value)}
          />
        </LabeledField>
        <div>
          <LabeledField
            label="Title pattern (regex; only matching titles are ingested, empty takes all)"
            htmlFor="src-title-pattern"
          >
            <Input
              id="src-title-pattern"
              className="w-full font-mono text-xs"
              placeholder={
                patternLoading
                  ? 'reading the saved pattern'
                  : 'new grad|early career|intern|engineer i\b'
              }
              disabled={patternLoading}
              value={titlePattern}
              onChange={(e) => setTitlePattern(e.target.value)}
            />
          </LabeledField>

          {/* What the SAVED pattern is costing, from the server's judgment
              of every title this board has listed. The suspicion this
              exists to test: the title regex is working against us. */}
          {currentStats && !patternDirty && (
            <p className="mt-2 text-xs text-[var(--x-slate)] tabular-nums">
              This pattern admits {fmtInt(currentStats.admitted)} of{' '}
              {fmtInt(currentStats.titles)} titles the board has listed
              {currentStats.excluded > 0 && (
                <>
                  {' '}
                  and drops {fmtInt(currentStats.excluded)}.{' '}
                  <button
                    type="button"
                    className={quietLink}
                    onClick={() => {
                      setScreenedOpen((v) => !v)
                      if (screened === null) loadScreened(0)
                    }}
                  >
                    {screenedOpen ? 'hide what it drops' : 'see what it drops'}
                  </button>
                </>
              )}
              {currentStats.excluded === 0 && '.'}
            </p>
          )}

          {patternDirty && !previewMissing && (
            <div className="mt-2 rounded border border-[var(--x-hair)] bg-[var(--x-wash)] px-3 py-2">
              {previewFor !== titlePattern.trim() ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs text-[var(--x-slate)]">
                    Preview what this pattern admits before saving it.
                  </span>
                  <Btn
                    variant="outline"
                    size="sm"
                    disabled={previewBusy}
                    onClick={runPreview}
                  >
                    {previewBusy ? 'Judging…' : 'Preview pattern'}
                  </Btn>
                </div>
              ) : (
                preview && (
                  <div className="space-y-2 text-xs">
                    <p className="text-[var(--x-ink)] tabular-nums">
                      Would admit {fmtInt(preview.admitted)} of{' '}
                      {fmtInt(preview.titles)} listed titles
                      {currentStats && (
                        <span className="text-[var(--x-slate)]">
                          {' '}
                          (now {fmtInt(currentStats.admitted)})
                        </span>
                      )}
                      : {fmtInt(preview.would_add)} screened titles come in,{' '}
                      {fmtInt(preview.would_drop)} catalog titles fall out.
                    </p>
                    {preview.samples.admitted.length > 0 && (
                      <div>
                        <SectionLabel>Would admit, sampled</SectionLabel>
                        <ul className="mt-1 space-y-1 text-[var(--x-slate)]">
                          {preview.samples.admitted.map((t, i) => (
                            <li key={i} className="truncate">
                              {t}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {preview.samples.excluded.length > 0 && (
                      <div>
                        <SectionLabel>Would exclude, sampled</SectionLabel>
                        <ul className="mt-1 space-y-1 text-[var(--x-ash)]">
                          {preview.samples.excluded.map((t, i) => (
                            <li key={i} className="truncate">
                              {t}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )
              )}
            </div>
          )}

          {screenedOpen && (
            <div className="mt-2 rounded border border-[var(--x-hair)] p-2.5">
              {/* The skeleton promises a load in flight; after a failure
                  that promise is false, so only one of the three states
                  shows. */}
              {screened === null && !screenedFailed && (
                <div className="space-y-2">
                  <Skeleton className="h-3 w-2/3" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-3 w-3/4" />
                </div>
              )}
              {screenedFailed && (
                <Notice
                  tone="danger"
                  actions={
                    <Btn
                      variant="outline"
                      size="sm"
                      onClick={() => loadScreened(0)}
                    >
                      Retry
                    </Btn>
                  }
                >
                  Could not load the screened postings.
                </Notice>
              )}
              {screened !== null && (
                <>
                  <p className="text-xs text-[var(--x-slate)] tabular-nums">
                    {fmtInt(screened.total)} postings this board lists that the
                    pattern did not admit, newest first.
                  </p>
                  <ul className="mt-2 space-y-2">
                    {screened.rows.map((r) => (
                      <li key={r.url} className="text-xs">
                        <span className="text-[var(--x-ink)]">{r.title}</span>
                        <SubLine>
                          {r.company && <>{r.company} · </>}
                          {/* fmtDate pins the date-only string to local
                              midnight; parsing it raw reads as UTC and
                              shows yesterday anywhere west of it. */}
                          {r.date_posted && <>{fmtDate(r.date_posted)}</>}
                        </SubLine>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {screened?.has_more && (
                <Btn
                  variant="ghost"
                  size="sm"
                  className="mt-2"
                  onClick={() => loadScreened(screened.rows.length)}
                >
                  Load more
                </Btn>
              )}
            </div>
          )}
        </div>
        {hasIntervals && (
          <LabeledField
            label="Pull at least every N hours (optional)"
            htmlFor="src-interval"
          >
            <div className="flex items-center gap-2">
              <Input
                id="src-interval"
                className="w-24 text-right tabular-nums"
                inputMode="numeric"
                placeholder={isNew ? '1' : ''}
                value={intervalDraft}
                onChange={(e) => setIntervalDraft(e.target.value)}
              />
              <span className="text-xs text-[var(--x-slate)]">hours</span>
            </div>
          </LabeledField>
        )}

        <div className="flex flex-wrap items-center gap-2 border-t border-[var(--x-hair)] pt-4">
          {mustPreview && (
            <span className="w-full text-xs text-[var(--x-slate)]">
              Preview the pattern change above before saving it.
            </span>
          )}
          <Btn
            variant="primary"
            disabled={busy || !dirty || mustPreview || patternLoading}
            onClick={() => {
              // The pattern about to be written is the one the next dirty
              // check compares against; the list row will not carry it.
              setSavedPattern(titlePattern.trim())
              // Empty draft = no cap: cleared through pull_cap_hours on a
              // source that has one, left out otherwise. Anything else
              // travels, parsed when it is a number and raw when it is not,
              // so the refusal is the API's own sentence.
              const trimmed = intervalDraft.trim()
              const parsed =
                trimmed === ''
                  ? undefined
                  : Number.isFinite(Number(trimmed))
                    ? Number(trimmed)
                    : trimmed
              const servesCap = Boolean(src && 'pull_cap_hours' in src)
              const cap =
                servesCap && parsed === undefined && intervalCurrent !== ''
                  ? null
                  : parsed
              const capField =
                !hasIntervals || cap === undefined
                  ? {}
                  : servesCap
                    ? { pull_cap_hours: cap }
                    : { ingest_interval_hours: cap ?? undefined }
              onSave(
                isNew ? name.trim() : (src?.name ?? ''),
                {
                  description: description.trim(),
                  listings_url: url.trim(),
                  company: company.trim(),
                  title_pattern: titlePattern.trim(),
                  ...capField,
                },
                isNew,
              )
            }}
          >
            <Save className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
            {isNew ? 'Add source' : 'Save changes'}
          </Btn>
          {!isNew && src && (
            <Btn
              variant="outline"
              disabled={busy || pulling}
              title={
                pulling
                  ? `A pull is ${src.task?.status ?? 'in flight'} for this board; the result lands on its own.`
                  : 'Pull just this source now'
              }
              onClick={() => onPull(src.name)}
            >
              <DownloadCloud className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
              {pulling ? 'Pulling…' : 'Pull now'}
            </Btn>
          )}
          <Btn variant="ghost" onClick={onClose}>
            Close
          </Btn>
        </div>

        {!isNew && src && (
          <div className="border-t border-[var(--x-hair)] pt-4">
            {deleteBlocked === null ? (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Prose className="text-xs">
                  Deleting is permanent. Turning a source off already stops
                  pulls; delete only dead ones.
                </Prose>
                <ConfirmBtn
                  variant="outline"
                  className="text-[var(--x-danger)]"
                  confirm="Really delete?"
                  disabled={busy}
                  onConfirm={() => onDelete(src.name, false)}
                >
                  <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} /> Delete
                  source
                </ConfirmBtn>
              </div>
            ) : (
              <Notice
                tone="danger"
                actions={
                  <>
                    <ConfirmBtn
                      variant="outline"
                      size="sm"
                      className="text-[var(--x-danger)]"
                      confirm="Orphan and delete?"
                      disabled={busy}
                      onConfirm={() => onDelete(src.name, true)}
                    >
                      Delete anyway
                    </ConfirmBtn>
                    <Btn variant="ghost" size="sm" onClick={onDismissBlocked}>
                      Keep source
                    </Btn>
                  </>
                }
              >
                Not deleted: this source still has{' '}
                <span className="tabular-nums">
                  {fmtInt(deleteBlocked.jobs)}
                </span>{' '}
                job{deleteBlocked.jobs === 1 ? '' : 's'},{' '}
                <span className="tabular-nums">
                  {deleteBlocked.subscribers}
                </span>{' '}
                subscriber{deleteBlocked.subscribers === 1 ? '' : 's'}, and{' '}
                <span className="tabular-nums">
                  {fmtInt(deleteBlocked.board_rows)}
                </span>{' '}
                board row{deleteBlocked.board_rows === 1 ? '' : 's'}. Deleting
                anyway orphans them into a source that no longer exists, and
                there is no undo.
              </Notice>
            )}
          </div>
        )}
      </div>
    </Drawer>
  )
}

/** The cap editor's starting text: the source's own cap where the API
 *  serves one (`pull_cap_hours`, empty for none), else the interval an
 *  older API serves. */
function capDraft(src: AdminSource | null | undefined): string {
  if (src && 'pull_cap_hours' in src) {
    return typeof src.pull_cap_hours === 'number'
      ? String(src.pull_cap_hours)
      : ''
  }
  return typeof src?.ingest_interval_hours === 'number'
    ? String(src.ingest_interval_hours)
    : ''
}
