'use client'

import { useCallback, useEffect, useState } from 'react'
import { Plus, Save, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  Input,
  LoadState,
  Menu,
  Panel,
  PanelHead,
  Prose,
  Skeleton,
  Tag,
} from '@/app/admin/ui/kit'
import { errorMessage } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'

interface GroupBudget {
  group_name: string
  weekly_token_budget: number | null
  /** null = default policy; [] = nothing runnable on the owner key. */
  allowed_models: string[] | null
}

/**
 * Owner-key access by group: which groups may spend the owner's
 * OpenAI key and how many tokens per week. Empty budget = unlimited;
 * deleting a row removes the group's owner-key access entirely (its members
 * fall back to bring-your-own-key). Changes apply on the next bootstrap.
 * Lives as the "Budgets" tab of the Users page.
 * Deployment settings (signups, per-host pacing, tunables) live on the
 * Config page; this tab is only about a group's access to the owner's key.
 */

export function BudgetsTab() {
  const [groups, setGroups] = useState<GroupBudget[] | null>(null)
  const [catalogModels, setCatalogModels] = useState<string[]>([])
  // Per-group model edits: undefined = untouched, null = default policy.
  const [modelEdits, setModelEdits] = useState<
    Record<string, string[] | null | undefined>
  >({})
  /** The typed budget, per group, until it is saved. */
  const [edits, setEdits] = useState<Record<string, string>>({})
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [groupsFailed, setGroupsFailed] = useState(false)

  const load = useCallback(() => {
    fetch(`${BASE_PATH}/admin/api/group-budgets`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { groups: GroupBudget[]; catalog_models: string[] }) => {
        setGroups(Array.isArray(d.groups) ? d.groups : [])
        setCatalogModels(
          Array.isArray(d.catalog_models) ? d.catalog_models : [],
        )
      })
      .catch(() => {
        // NOT setGroups([]): that renders "No groups have owner-key
        // access yet", a false claim about ACCESS CONTROL made by a
        // failed request, with only an expiring toast disagreeing.
        setGroupsFailed(true)
      })
  }, [])

  useEffect(load, [load])

  /** Resolves whether the write was saved. */
  const save = useCallback(
    (
      name: string,
      raw: string,
      allowedModels: string[] | null | undefined,
    ): Promise<boolean> => {
      const trimmed = raw.trim()
      const budget = trimmed === '' ? null : Number(trimmed)
      if (budget !== null && (!Number.isInteger(budget) || budget < 0)) {
        toast(
          'Budget must be a whole number of tokens, or blank for unlimited.',
        )
        return Promise.resolve(false)
      }
      setBusy(name)
      return fetch(`${BASE_PATH}/admin/api/group-budgets`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          group_name: name,
          weekly_token_budget: budget,
          allowed_models: allowedModels ?? null,
        }),
      })
        .then(async (r) => {
          if (r.ok) return r.json()
          const payload = (await r.json().catch(() => null)) as unknown
          throw new Error(errorMessage(payload) ?? String(r.status))
        })
        .then(() => {
          toast.success(`Saved ${name}.`)
          setEdits((prev) => {
            const next = { ...prev }
            delete next[name]
            return next
          })
          setModelEdits((prev) => {
            const next = { ...prev }
            delete next[name]
            return next
          })
          load()
          return true
        })
        .catch((e: Error) => {
          toast.error(e.message || 'could not save')
          return false
        })
        .finally(() => setBusy(null))
    },
    [load],
  )

  const remove = useCallback(
    (name: string) => {
      setBusy(name)
      fetch(`${BASE_PATH}/admin/api/group-budgets`, {
        method: 'DELETE',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ group_name: name }),
      })
        .then(async (r) => {
          if (r.ok) return r.json()
          const payload = (await r.json().catch(() => null)) as unknown
          throw new Error(errorMessage(payload) ?? String(r.status))
        })
        .then(() => {
          toast.success(`${name} no longer has owner-key access.`)
          load()
        })
        .catch((e: Error) => toast.error(`could not remove: ${e.message}`))
        .finally(() => setBusy(null))
    },
    [load],
  )

  return (
    <Panel>
      <PanelHead title="Group budgets" />
      {/* Prose, not PanelHead's description slot: multiple sentences of
          running text want leading-relaxed, which the description slot
          does not carry. */}
      <Prose className="mt-1 text-xs">
        Blank budget means unlimited. Model default: unlimited tiers see every
        available model; budgeted tiers the standard set. Removing a group cuts
        its owner-key access entirely; its members can still bring their own
        key. Changes take effect on each user&apos;s next visit.
      </Prose>

      {groupsFailed && groups === null ? (
        <div className="mt-3">
          <LoadState state="error" noun="group budgets" />
        </div>
      ) : groups === null ? (
        <div className="mt-3 space-y-2">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-16 w-full" />
          ))}
        </div>
      ) : (
        <ul className="mt-3 divide-y divide-[var(--x-hair)]">
          {groups.map((g) => {
            const value =
              edits[g.group_name] ??
              (g.weekly_token_budget === null
                ? ''
                : String(g.weekly_token_budget))
            const modelEdit = modelEdits[g.group_name]
            const models: string[] | null =
              modelEdit !== undefined ? modelEdit : g.allowed_models
            const dirty =
              edits[g.group_name] !== undefined ||
              modelEdits[g.group_name] !== undefined
            return (
              <li key={g.group_name} className="py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="min-w-40 font-mono text-sm text-[var(--x-ink)]">
                    {g.group_name}
                  </span>
                  {/* The budget and its unit wrap as one: at 390px the
                      unit fell to the next line alone, under the input
                      it names. */}
                  <span className="flex items-center gap-2">
                    <Input
                      aria-label={`Weekly token budget for ${g.group_name}`}
                      inputMode="numeric"
                      placeholder="unlimited"
                      className="w-36 text-right tabular-nums"
                      value={value}
                      onChange={(e) =>
                        setEdits((prev) => ({
                          ...prev,
                          [g.group_name]: e.target.value,
                        }))
                      }
                    />
                    <span className="text-xs text-[var(--x-ash)]">
                      tokens/week
                    </span>
                  </span>
                  <div className="ml-auto flex gap-1">
                    <Btn
                      variant="outline"
                      disabled={busy !== null || !dirty}
                      onClick={() => save(g.group_name, value, models)}
                    >
                      <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save
                    </Btn>
                    <ConfirmBtn
                      disabled={busy !== null}
                      title="Remove owner-key access for this group"
                      aria-label={`Remove owner-key access for ${g.group_name}`}
                      confirm={
                        <>
                          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                          Really remove?
                        </>
                      }
                      onConfirm={() => remove(g.group_name)}
                    >
                      <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
                    </ConfirmBtn>
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 pl-1">
                  <span className="text-xs text-[var(--x-ash)]">models:</span>
                  {models === null ? (
                    <>
                      <Tag tone="quiet">Default</Tag>
                      <Btn
                        variant="ghost"
                        className="h-6 px-1.5 text-xs"
                        title="Pick exactly which models this tier may run"
                        onClick={() =>
                          setModelEdits((prev) => ({
                            ...prev,
                            [g.group_name]: [...catalogModels],
                          }))
                        }
                      >
                        Customise
                      </Btn>
                    </>
                  ) : (
                    <>
                      {/* A model list is a STATE, and indigo never marks
                            status; the acting chip is the kit's Tag with
                            its click removing the model, its aria-label
                            carrying the verb (the nested x was a ~10px
                            target wearing nothing). */}
                      {models.map((m) => (
                        <Tag
                          key={m}
                          tone="neutral"
                          aria-label={`Remove ${m} from ${g.group_name}`}
                          onClick={() =>
                            setModelEdits((prev) => ({
                              ...prev,
                              [g.group_name]: models.filter((x) => x !== m),
                            }))
                          }
                        >
                          {m} ✕
                        </Tag>
                      ))}
                      {catalogModels.filter((m) => !models.includes(m)).length >
                        0 && (
                        <Menu
                          value={null}
                          onChange={(v) => {
                            if (!v) return
                            setModelEdits((prev) => ({
                              ...prev,
                              [g.group_name]: [...models, v],
                            }))
                          }}
                          required
                          placeholder="add model…"
                          label={`Add a model for ${g.group_name}`}
                          options={catalogModels
                            .filter((m) => !models.includes(m))
                            .map((m) => ({ value: m, label: m }))}
                        />
                      )}
                      <Btn
                        variant="ghost"
                        className="h-6 px-1.5 text-xs"
                        title="Back to the default policy"
                        onClick={() =>
                          setModelEdits((prev) => ({
                            ...prev,
                            [g.group_name]: null,
                          }))
                        }
                      >
                        Use default
                      </Btn>
                      {models.length === 0 && (
                        <span className="text-xs text-[var(--x-danger)]">
                          Empty list: this tier can run nothing on the shared
                          key.
                        </span>
                      )}
                    </>
                  )}
                </div>
              </li>
            )
          })}
          {groups.length === 0 && (
            <li className="py-2 text-sm text-[var(--x-ash)]">
              No groups have owner-key access yet.
            </li>
          )}
        </ul>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-[var(--x-hair)] pt-3">
        <Input
          aria-label="Group name"
          placeholder="group name"
          className="w-56 font-mono"
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
        />
        <Btn
          variant="outline"
          // Until the list is read, which names exist is unknown, and
          // granting one that does would reset it (below).
          disabled={!newName.trim() || busy !== null || groups === null}
          onClick={() => {
            const name = newName.trim()
            // The write is an upsert: granting a group that has access
            // would put it back to unlimited on the default models.
            if (groups?.some((g) => g.group_name === name)) {
              toast.error(`${name} already has access; change it in its row.`)
              return
            }
            void save(name, '', null).then((ok) => {
              if (ok) setNewName('')
            })
          }}
        >
          <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Grant access
        </Btn>
        <span className="text-xs text-[var(--x-ash)]">
          New groups start unlimited; set a number after adding.
        </span>
      </div>
    </Panel>
  )
}
