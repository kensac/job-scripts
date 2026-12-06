'use client'

import { useState } from 'react'
import { useTranslations } from 'next-intl'
import { toast } from 'sonner'
import { errorMessage, fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import type { ModelPrice, ModelPrices } from '@/app/admin/lib/api/model-prices'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Input,
  LabeledField,
  Ledger,
  LedgerHead,
  Notice,
  PageHeader,
  Panel,
  PanelHead,
  Tag,
  Td,
  Th,
  Tr,
  useConnection,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'

const ENDPOINT = `${BASE_PATH}/admin/api/model-prices`

/** Dollars per million tokens, to the cent and below it when the rate is
 *  that small. */
function usd(n: number): string {
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`
}

interface Draft {
  model: string
  input: string
  output: string
  cached: string
  note: string
}

const EMPTY: Draft = { model: '', input: '', output: '', cached: '', note: '' }

/** A rate typed into the form: a number, zero or more, or null. */
function parseRate(raw: string): number | null {
  if (raw.trim() === '') return null
  const n = Number(raw)
  return Number.isFinite(n) && n >= 0 ? n : null
}

/**
 * Prices for the models no provider datasheet lists: a local model, an
 * OpenAI-compatible endpoint the instance or a person brings, the
 * embedding model. A model priced by neither is refused before it is
 * called, so it never runs uncounted; this is where it gets a price.
 * Setting a price appends one from now: calls already made keep the price
 * they were recorded at.
 */
export default function ModelPricesPage() {
  const t = useTranslations('ModelPrices')
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)

  const list = useConnection<ModelPrice, ModelPrices>({
    query: 'model-prices',
    nodeKey: (r) => r.model,
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ first: String(first) })
      if (after) qs.set('after', after)
      return fetchListJson(`${ENDPOINT}?${qs}`, signal)
    },
  })

  const input = parseRate(draft.input)
  const output = parseRate(draft.output)
  const cached = parseRate(draft.cached)
  const cachedBad = draft.cached.trim() !== '' && cached === null
  const ready =
    draft.model.trim() !== '' && input !== null && output !== null && !cachedBad

  const set = (field: keyof Draft) => (e: { target: { value: string } }) =>
    setDraft((d) => ({ ...d, [field]: e.target.value }))

  const edit = (row: ModelPrice) => {
    setRefusal(null)
    setDraft({
      model: row.model,
      input: String(row.rate_in_per_mtok),
      output: String(row.rate_out_per_mtok),
      cached:
        row.rate_cached_in_per_mtok === null
          ? ''
          : String(row.rate_cached_in_per_mtok),
      note: row.note,
    })
    document.getElementById('price-model')?.focus()
  }

  const save = async () => {
    if (!ready) return
    setSaving(true)
    setRefusal(null)
    try {
      const r = await fetch(ENDPOINT, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          // Sent as typed: a call is priced by the exact configured name.
          model: draft.model,
          rate_in_per_mtok: input,
          rate_out_per_mtok: output,
          rate_cached_in_per_mtok: cached,
          note: draft.note,
        }),
      })
      if (r.ok) {
        toast.success(t('saved', { model: draft.model }))
        setDraft(EMPTY)
        list.refresh()
        return
      }
      // Kept on screen beside the form, which keeps what was typed.
      setRefusal(
        errorMessage(await r.json().catch(() => null)) ??
          t('failed', { status: r.status }),
      )
    } catch {
      setRefusal(t('unreachable'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      <PageHeader
        title={t('title')}
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description={t('description')}
      />

      <Panel>
        <PanelHead title={t('form.title')} description={t('form.body')} />
        <form
          className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <LabeledField
            label={t('form.model')}
            htmlFor="price-model"
            className="sm:col-span-2 lg:col-span-4"
            hint={t('form.modelHint')}
          >
            <Input
              id="price-model"
              className="w-full"
              autoComplete="off"
              spellCheck={false}
              value={draft.model}
              onChange={set('model')}
            />
          </LabeledField>
          <LabeledField label={t('form.input')} htmlFor="price-in">
            <Input
              id="price-in"
              className="w-full"
              inputMode="decimal"
              value={draft.input}
              onChange={set('input')}
            />
          </LabeledField>
          <LabeledField label={t('form.output')} htmlFor="price-out">
            <Input
              id="price-out"
              className="w-full"
              inputMode="decimal"
              value={draft.output}
              onChange={set('output')}
            />
          </LabeledField>
          <LabeledField
            label={t('form.cached')}
            htmlFor="price-cached"
            hint={cachedBad ? t('form.cachedBad') : t('form.cachedHint')}
          >
            <Input
              id="price-cached"
              className="w-full"
              inputMode="decimal"
              aria-invalid={cachedBad || undefined}
              value={draft.cached}
              onChange={set('cached')}
            />
          </LabeledField>
          <LabeledField label={t('form.note')} htmlFor="price-note">
            <Input
              id="price-note"
              className="w-full"
              maxLength={500}
              value={draft.note}
              onChange={set('note')}
            />
          </LabeledField>
          {refusal !== null && (
            <Notice tone="danger" className="sm:col-span-2 lg:col-span-4">
              {refusal}
            </Notice>
          )}
          <div className="flex gap-2 sm:col-span-2 lg:col-span-4">
            <Btn
              type="submit"
              variant="primary"
              disabled={!ready || saving}
              aria-busy={saving || undefined}
            >
              {saving ? t('form.saving') : t('form.save')}
            </Btn>
            {draft !== EMPTY && (
              <Btn
                type="button"
                variant="ghost"
                disabled={saving}
                onClick={() => {
                  setDraft(EMPTY)
                  setRefusal(null)
                }}
              >
                {t('form.clear')}
              </Btn>
            )}
          </div>
        </form>
      </Panel>

      <Panel flush className="mt-4">
        {(list.nodes.length > 0 || list.status !== 'ready') && (
          <Ledger minW={760} busy={list.switching}>
            <LedgerHead>
              <Th>{t('col.model')}</Th>
              <Th>{t('col.input')}</Th>
              <Th>{t('col.cached')}</Th>
              <Th>{t('col.output')}</Th>
              <Th>{t('col.since')}</Th>
              <Th>{t('col.note')}</Th>
            </LedgerHead>
            <tbody>
              {list.nodes.map((r) => (
                <Tr
                  key={r.model}
                  label={t('editRow', { model: r.model })}
                  onOpen={() => edit(r)}
                  className="align-top"
                >
                  <Td className="py-2 font-mono text-xs text-[var(--x-ink)]">
                    {r.model}
                    {r.datasheet_priced && (
                      <Tag tone="quiet" className="ml-2">
                        {t('datasheet')}
                      </Tag>
                    )}
                  </Td>
                  <Td nowrap className="py-2 tabular-nums">
                    {usd(r.rate_in_per_mtok)}
                  </Td>
                  <Td
                    nowrap
                    className="py-2 text-[var(--x-slate)] tabular-nums"
                  >
                    {r.rate_cached_in_per_mtok === null
                      ? t('cachedAtInput')
                      : usd(r.rate_cached_in_per_mtok)}
                  </Td>
                  <Td nowrap className="py-2 tabular-nums">
                    {usd(r.rate_out_per_mtok)}
                  </Td>
                  <Td
                    nowrap
                    className="py-2 text-[var(--x-slate)] tabular-nums"
                  >
                    {fmtDateTime(r.effective_from)}
                    {r.changes > 1 && (
                      <span className="block text-xs text-[var(--x-ash)]">
                        {t('changes', { count: r.changes })}
                      </span>
                    )}
                  </Td>
                  <Td className="min-w-[12rem] py-2 text-xs text-[var(--x-slate)]">
                    {r.note}
                  </Td>
                </Tr>
              ))}
              <ConnectionRows
                list={list}
                cells={['text', 'short', 'short', 'short', 'short', 'wide']}
              />
            </tbody>
          </Ledger>
        )}
        <ConnectionFooter list={list} noun={t('noun')} empty={t('empty')} />
      </Panel>
    </div>
  )
}
