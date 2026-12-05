'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { FilterInsightTab } from '../components/filter-insight-tab'
import { fmtInt } from '@/app/admin/lib/format'
import { catalogOp as op } from '@/app/admin/lib/catalog-op'
import {
  Btn,
  ConfirmBtn,
  EmptyText,
  Input,
  Ledger,
  LedgerHead,
  LoadState,
  Menu,
  PageHeader,
  Panel,
  PanelHead,
  SwitchRow,
  SwitchX,
  TableSkeleton,
  TabRow,
  Tag,
  Td,
  TextArea,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'

interface Preset {
  id: string
  name: string
  description: string
  prompt: string
  on_ambiguous: string
  fail_closed: boolean
  active: boolean
}

/**
 * The standard filters users can adopt with one click. `on ambiguous`
 * decides what happens when the AI cannot tell; fail closed drops a posting
 * when the AI call itself fails.
 */
export default function PresetsPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const [presets, setPresets] = useState<Preset[] | null>(null)
  const [loadFailedP, setLoadFailedP] = useState(false)
  const [busy, setBusy] = useState(false)
  const [editing, setEditing] = useState<Preset | null>(null)
  const [pName, setPName] = useState('')
  const [pDescription, setPDescription] = useState('')
  const [pPrompt, setPPrompt] = useState('')
  const [pAmbiguous, setPAmbiguous] = useState('keep')
  const [pFailClosed, setPFailClosed] = useState(false)
  const [formOpen, setFormOpen] = useState(false)

  const load = useCallback(() => {
    // requests=0: this page needs the presets alone, and was fetching
    // the whole requests inbox to get them (the sources page's waste,
    // mirrored).
    fetch(`${BASE_PATH}/admin/api/catalog?requests=0`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { presets: Preset[] }) =>
        setPresets(Array.isArray(d.presets) ? d.presets : []),
      )
      .catch(() => {
        // Not setPresets([]): a failed read rendered 'No presets yet.'
        setLoadFailedP(true)
      })
  }, [])

  useEffect(load, [load])

  const startEdit = useCallback((preset: Preset | null) => {
    setEditing(preset)
    setPName(preset?.name ?? '')
    setPDescription(preset?.description ?? '')
    setPPrompt(preset?.prompt ?? '')
    setPAmbiguous(preset?.on_ambiguous ?? 'keep')
    setPFailClosed(preset?.fail_closed ?? false)
    setFormOpen(true)
  }, [])

  const savePreset = useCallback(() => {
    if (!pName.trim() || !pPrompt.trim()) {
      toast('A preset needs a name and a prompt.')
      return
    }
    setBusy(true)
    const payload = {
      name: pName.trim(),
      description: pDescription.trim(),
      prompt: pPrompt.trim(),
      on_ambiguous: pAmbiguous,
      fail_closed: pFailClosed,
      active: editing?.active ?? true,
    }
    ;(editing
      ? op({ op: 'preset_update', id: editing.id, patch: payload })
      : op({ op: 'preset_create', preset: payload })
    )
      .then(() => {
        toast.success('Preset saved.')
        setFormOpen(false)
        setEditing(null)
        load()
      })
      // The API's own refusal, not a generic sentence: "could not save the
      // preset" cannot tell a name collision from a rejected prompt.
      .catch((e: Error) => toast.error(`not saved: ${e.message}`))
      .finally(() => setBusy(false))
  }, [pName, pDescription, pPrompt, pAmbiguous, pFailClosed, editing, load])

  const tab = searchParams.get('tab') === 'insight' ? 'insight' : 'presets'
  const setTab = useCallback(
    (t: 'presets' | 'insight') => {
      // Dropping ?hash when leaving the insight tab keeps a stale drawer
      // from reopening the next time someone returns to it.
      router.push(t === 'insight' ? `${pathname}?tab=insight` : pathname, {
        scroll: false,
      })
    },
    [router, pathname],
  )

  return (
    <div>
      <PageHeader
        title="Filters"
        count={
          tab === 'presets' && presets !== null
            ? fmtInt(presets.length)
            : undefined
        }
        description={
          tab === 'insight'
            ? 'What each filter does with what it sees: how much it rejects, for what, and the postings it dropped.'
            : 'The ready-made filters every tracker user sees in their gallery. Adopting one copies it; editing here only changes what future adopters get.'
        }
        actions={
          tab === 'presets' ? (
            <Btn variant="primary" onClick={() => startEdit(null)}>
              <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> New preset
            </Btn>
          ) : undefined
        }
      />

      {/* A filter and what it did are one subject; they were two pages and
          Kanishk read that separation as arbitrary, which it was. The tab is
          subordinate to the filters it describes rather than a peer surface,
          which is why it belongs inside this page rather than beside it. */}
      <div className="mb-4">
        <TabRow
          tabs={[
            {
              label: 'Presets',
              active: tab === 'presets',
              onClick: () => setTab('presets'),
            },
            {
              label: 'What they rejected',
              active: tab === 'insight',
              onClick: () => setTab('insight'),
            },
          ]}
        />
      </div>

      {tab === 'insight' && <FilterInsightTab />}

      {tab === 'presets' && formOpen && (
        <Panel className="mb-4">
          <PanelHead
            title={editing ? `Editing "${editing.name}"` : 'New preset'}
          />
          <div className="mt-2 grid gap-2 lg:grid-cols-2">
            <Input
              aria-label="Preset name"
              placeholder="name"
              value={pName}
              onChange={(e) => setPName(e.target.value)}
            />
            <Input
              aria-label="Preset description"
              placeholder="one-line description users see"
              value={pDescription}
              onChange={(e) => setPDescription(e.target.value)}
            />
          </div>
          {/* A filter prompt is several sentences of natural language, and
              h-28 showed about seven lines of it, so authoring one meant
              scrolling a porthole. */}
          <TextArea
            aria-label="Preset prompt"
            className="mt-2 h-44 w-full"
            placeholder="the filter prompt"
            value={pPrompt}
            onChange={(e) => setPPrompt(e.target.value)}
          />
          <div className="mt-1 text-[11px] text-[var(--x-ash)] tabular-nums">
            {pPrompt.length} characters
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-4 text-sm text-[var(--x-ink)]">
            <span className="flex items-center gap-1.5 text-xs text-[var(--x-slate)]">
              on ambiguous
              <Menu
                required
                value={pAmbiguous}
                onChange={(v) => setPAmbiguous(v ?? 'keep')}
                placeholder="keep"
                label="On ambiguous"
                options={[
                  { value: 'keep', label: 'keep' },
                  { value: 'drop', label: 'drop' },
                ]}
              />
            </span>
            <SwitchRow
              checked={pFailClosed}
              onChange={setPFailClosed}
              label="fail closed"
            />
          </div>
          <div className="mt-3 flex gap-1.5">
            <Btn variant="primary" onClick={savePreset} disabled={busy}>
              Save preset
            </Btn>
            <Btn variant="ghost" onClick={() => setFormOpen(false)}>
              Cancel
            </Btn>
          </div>
        </Panel>
      )}

      {tab === 'presets' && (
        <Panel flush>
          {loadFailedP && presets === null && (
            <div className="p-4">
              <LoadState state="error" noun="presets" />
            </div>
          )}
          {!loadFailedP && presets === null && (
            <TableSkeleton rows={6} cols={5} />
          )}
          {presets !== null && (
            <Ledger minW={760}>
              <LedgerHead>
                <td className="w-12 px-4" />
                <Th>Preset</Th>
                <Th>What users see</Th>
                <Th>Behavior</Th>
                <td className="w-28" />
              </LedgerHead>
              <tbody>
                {presets.map((p) => (
                  <Tr key={p.id} onOpen={() => startEdit(p)}>
                    <Td onClick={(e) => e.stopPropagation()}>
                      <SwitchX
                        aria-label={`Preset ${p.name} visible to users`}
                        checked={p.active}
                        onCheckedChange={(active) => {
                          // Optimistic for the finger, honest on refusal:
                          // a switch left showing a state the API rejected
                          // is a lost write behind an expiring toast.
                          const show = (v: boolean) =>
                            setPresets(
                              (prev) =>
                                prev?.map((x) =>
                                  x.id === p.id ? { ...x, active: v } : x,
                                ) ?? prev,
                            )
                          show(active)
                          op({
                            op: 'preset_update',
                            id: p.id,
                            patch: { active },
                          }).catch(() => {
                            show(!active)
                            toast.error('could not update the preset')
                          })
                        }}
                      />
                    </Td>
                    <Td>
                      <span className="flex items-center gap-1.5">
                        <span className="text-[var(--x-ink)]">{p.name}</span>
                        {p.active && <Tag tone="good">live</Tag>}
                      </span>
                    </Td>
                    {/* Sentences wrap; they were a truncated half line
                        over a truncated mono line (Kanishk: unreadable).
                        The prompt is prose a user reads, not an id, so it
                        is set as text and clamped, with the full text in
                        the editor the row opens. */}
                    <Td className="min-w-[24rem] py-2">
                      <div className="text-[var(--x-ink)]">
                        {p.description || 'no description'}
                      </div>
                      <div className="line-clamp-2 text-xs leading-relaxed text-[var(--x-slate)]">
                        {p.prompt}
                      </div>
                    </Td>
                    <Td nowrap className="text-xs text-[var(--x-ash)]">
                      {p.on_ambiguous === 'drop' ? 'drops' : 'keeps'} when
                      unsure
                      {p.fail_closed ? ' · fail closed' : ''}
                    </Td>
                    <Td onClick={(e) => e.stopPropagation()}>
                      <span className="flex items-center justify-end gap-1">
                        <Btn
                          variant="ghost"
                          size="sm"
                          onClick={() => startEdit(p)}
                        >
                          Edit
                        </Btn>
                        <ConfirmBtn
                          size="sm"
                          aria-label={`Delete preset ${p.name}`}
                          confirm={
                            <>
                              <Trash2
                                className="h-3.5 w-3.5"
                                strokeWidth={1.5}
                              />
                              Really delete?
                            </>
                          }
                          onConfirm={() => {
                            op({ op: 'preset_delete', id: p.id })
                              .then(load)
                              .catch(() => toast.error('could not delete'))
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                        </ConfirmBtn>
                      </span>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Ledger>
          )}
          {presets !== null && presets.length === 0 && (
            <EmptyText>No presets yet.</EmptyText>
          )}
        </Panel>
      )}
    </div>
  )
}
