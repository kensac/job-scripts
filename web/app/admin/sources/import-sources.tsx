'use client'

import type { Schema } from '@jobtracker/api-client'
import { useTranslations } from 'next-intl'
import { useId, useState } from 'react'
import { api, data } from '@/lib/jobs/tracker/client/request'
import {
  Btn,
  Drawer,
  DrawerSection,
  Input,
  LabeledField,
  Ledger,
  LedgerHead,
  Metric,
  Notice,
  Tag,
  Td,
  TextArea,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'

type ImportBody = Schema<'SourceImportBody'>
type ImportResult = Schema<'SourceImport'>
type ImportedRow = Schema<'ImportedRow'>

/**
 * What the pasted or chosen JSON asks for: the resolver's report as it was
 * written (rows carry `status`), or rows a single create takes. The server
 * maps a report row to a source, so the page sends it unchanged.
 */
export function importInput(
  text: string,
): { report: ImportBody['report'] } | { rows: ImportBody['rows'] } | null {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return null
  }
  if (!Array.isArray(parsed) || parsed.length === 0) return null
  if (!parsed.every((row) => typeof row === 'object' && row !== null)) {
    return null
  }
  return parsed.every((row) => 'status' in row)
    ? { report: parsed as ImportBody['report'] }
    : { rows: parsed as ImportBody['rows'] }
}

type Phase =
  | { kind: 'idle' }
  | { kind: 'previewing' }
  | { kind: 'preview'; body: ImportBody; result: ImportResult }
  | { kind: 'applying'; body: ImportBody; result: ImportResult }
  | { kind: 'applied'; result: ImportResult }

function OutcomeTag({ row }: { row: ImportedRow }) {
  const t = useTranslations('SourceImport.outcome')
  switch (row.outcome) {
    case 'would_create':
      return <Tag tone="accent">{t('would_create')}</Tag>
    case 'created':
      return <Tag tone="good">{t('created')}</Tag>
    case 'duplicate':
      return (
        <Tag tone="quiet" wrap>
          {row.source_active === false
            ? t('duplicate_off', { source: row.source ?? '' })
            : t('duplicate', { source: row.source ?? '' })}
        </Tag>
      )
    default:
      return <Tag tone="danger">{row.code ?? t('refused')}</Tag>
  }
}

function Outcome({ result }: { result: ImportResult }) {
  const t = useTranslations('SourceImport')
  const refused = Object.entries(result.counts.refused)
  const refusedTotal = refused.reduce((sum, [, n]) => sum + n, 0)
  return (
    <>
      <div className="grid grid-cols-3 gap-3">
        <Metric
          label={result.applied ? t('counts.created') : t('counts.create')}
          value={fmtInt(result.counts.create)}
        />
        <Metric
          label={t('counts.duplicate')}
          value={fmtInt(result.counts.duplicate)}
        />
        <Metric
          label={t('counts.refused')}
          value={fmtInt(refusedTotal)}
          danger={refusedTotal > 0}
        />
      </div>
      {refused.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {refused.map(([code, n]) => (
            <Tag key={code} tone="danger">
              {t('refusedCode', { code, count: n })}
            </Tag>
          ))}
        </div>
      )}
      {result.bundle && (
        <p className="mt-3 text-xs text-[var(--x-slate)]">
          {t(
            result.applied
              ? result.bundle.created
                ? 'bundle.created'
                : 'bundle.extended'
              : result.bundle.created
                ? 'bundle.willCreate'
                : 'bundle.willExtend',
            { name: result.bundle.name, count: result.bundle.added.length },
          )}
        </p>
      )}
      <div className="mt-4 max-h-[50vh] overflow-y-auto">
        <Ledger minW={560} stack>
          <LedgerHead>
            <Th>{t('table.source')}</Th>
            <Th>{t('table.outcome')}</Th>
          </LedgerHead>
          <tbody>
            {result.rows.map((row, i) => (
              <Tr key={i} dense>
                <Td>
                  <div className="text-[var(--x-ink)]">{row.name}</div>
                  <div className="text-xs break-all text-[var(--x-slate)]">
                    {row.outcome === 'refused'
                      ? row.message
                      : (row.listings_url ?? '')}
                  </div>
                </Td>
                <Td>
                  <OutcomeTag row={row} />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      </div>
    </>
  )
}

/**
 * Many sources at once, from the board resolver's report: choose or paste
 * it, preview what the import would do row by row, then confirm. The
 * preview is the server running the import in a transaction it rolls back
 * (POST /v1/admin/sources/import with dry_run), so what is confirmed is
 * exactly what was previewed; any edit to the input asks for a new preview.
 */
export function SourceImportDrawer({
  open,
  onClose,
  onImported,
}: {
  open: boolean
  onClose: () => void
  onImported: () => void
}) {
  const t = useTranslations('SourceImport')
  const ids = useId()
  const [text, setText] = useState('')
  const [bundle, setBundle] = useState('')
  const [titlePattern, setTitlePattern] = useState('')
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const [failed, setFailed] = useState<string | null>(null)

  const input = text.trim() ? importInput(text) : null
  // An edit after a preview makes it stale: confirming sends what was
  // previewed, so nothing else may be confirmed.
  const edit = (apply: () => void) => {
    apply()
    setFailed(null)
    if (phase.kind !== 'applied') setPhase({ kind: 'idle' })
  }
  const reset = () => {
    setText('')
    setBundle('')
    setTitlePattern('')
    setFailed(null)
    setPhase({ kind: 'idle' })
  }

  const run = async (body: ImportBody) =>
    data(api.POST('/v1/admin/sources/import', { body }))

  const preview = async () => {
    if (!input) return
    const body: ImportBody = {
      ...input,
      bundle: bundle.trim() || null,
      title_pattern: titlePattern.trim() || null,
      dry_run: true,
    }
    setFailed(null)
    setPhase({ kind: 'previewing' })
    try {
      setPhase({ kind: 'preview', body, result: await run(body) })
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
      setPhase({ kind: 'idle' })
    }
  }

  const confirm = async () => {
    if (phase.kind !== 'preview') return
    const { body, result } = phase
    setFailed(null)
    setPhase({ kind: 'applying', body, result })
    try {
      const applied = await run({ ...body, dry_run: false })
      setPhase({ kind: 'applied', result: applied })
      onImported()
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
      setPhase({ kind: 'preview', body, result })
    }
  }

  const readFile = async (file: File | undefined) => {
    if (!file) return
    const content = await file.text()
    edit(() => setText(content))
  }

  const shown =
    phase.kind === 'preview' ||
    phase.kind === 'applying' ||
    phase.kind === 'applied'
      ? phase.result
      : null
  const writes =
    shown !== null &&
    (shown.counts.create > 0 || (shown.bundle?.added.length ?? 0) > 0)

  return (
    <Drawer open={open} onClose={onClose} title={t('title')}>
      <DrawerSection first label={t('input.heading')}>
        <p className="mb-3 text-xs leading-relaxed text-[var(--x-slate)]">
          {t('input.about')}
        </p>
        <LabeledField label={t('input.file')} htmlFor={`${ids}-file`}>
          <input
            id={`${ids}-file`}
            type="file"
            accept="application/json,.json"
            className="block w-full text-sm text-[var(--x-slate)]"
            disabled={phase.kind === 'applied'}
            onChange={(e) => void readFile(e.target.files?.[0])}
          />
        </LabeledField>
        <LabeledField
          className="mt-3"
          label={t('input.paste')}
          htmlFor={`${ids}-json`}
          hint={text.trim() && !input ? t('input.invalid') : undefined}
        >
          <TextArea
            id={`${ids}-json`}
            rows={6}
            className="w-full font-mono text-xs"
            value={text}
            disabled={phase.kind === 'applied'}
            onChange={(e) => edit(() => setText(e.target.value))}
          />
        </LabeledField>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <LabeledField
            label={t('input.bundle')}
            htmlFor={`${ids}-bundle`}
            hint={t('input.bundleHint')}
          >
            <Input
              id={`${ids}-bundle`}
              className="w-full"
              value={bundle}
              disabled={phase.kind === 'applied'}
              onChange={(e) => edit(() => setBundle(e.target.value))}
            />
          </LabeledField>
          <LabeledField
            label={t('input.pattern')}
            htmlFor={`${ids}-pattern`}
            hint={t('input.patternHint')}
          >
            <Input
              id={`${ids}-pattern`}
              className="w-full font-mono"
              value={titlePattern}
              disabled={phase.kind === 'applied'}
              onChange={(e) => edit(() => setTitlePattern(e.target.value))}
            />
          </LabeledField>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {phase.kind === 'applied' ? (
            <Btn onClick={reset}>{t('again')}</Btn>
          ) : (
            <>
              <Btn
                variant={phase.kind === 'preview' ? 'outline' : 'primary'}
                disabled={!input || phase.kind === 'previewing'}
                onClick={() => void preview()}
              >
                {phase.kind === 'previewing' ? t('previewing') : t('preview')}
              </Btn>
              {(phase.kind === 'preview' || phase.kind === 'applying') && (
                <Btn
                  variant="primary"
                  disabled={!writes || phase.kind === 'applying'}
                  onClick={() => void confirm()}
                >
                  {phase.kind === 'applying'
                    ? t('applying')
                    : t('confirm', { count: phase.result.counts.create })}
                </Btn>
              )}
            </>
          )}
        </div>
        {failed !== null && (
          <Notice tone="danger" className="mt-3">
            {t('failed', { reason: failed })}
          </Notice>
        )}
      </DrawerSection>
      {shown !== null && (
        <DrawerSection
          className="mt-4"
          label={shown.applied ? t('result.applied') : t('result.preview')}
        >
          {shown.applied && (
            <Notice tone="good" className="mb-3">
              {t('result.done', { count: shown.counts.create })}
            </Notice>
          )}
          <Outcome result={shown} />
        </DrawerSection>
      )}
    </Drawer>
  )
}
