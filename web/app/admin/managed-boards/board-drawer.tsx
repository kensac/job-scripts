'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Copy } from 'lucide-react'
import { toast } from 'sonner'
import type { ManagedBoard } from '@/app/admin/lib/api'
import {
  Btn,
  Drawer,
  DrawerSection,
  Field,
  FieldGrid,
  Input,
  LabeledField,
  LoadState,
  Notice,
  Skeleton,
  SubLine,
  SwitchRow,
  Tag,
  TextArea,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { BusyLabel } from './busy-label'
import { CostPanel } from './cost-panel'
import { type Draft, diffPatch, draftFrom } from './draft'
import { type ApiError, patch, req } from './request'
import { RunPanel } from './run-panel'
import { BASE_PATH } from '@/lib/base-path'

/** A LabeledField's shape: the 11px label over a control of `control`. */
function FieldSkeleton({ control }: { control: string }) {
  return (
    <div aria-hidden>
      <Skeleton className="mb-2 h-3 w-20" />
      <Skeleton className={`w-full ${control}`} />
    </div>
  )
}

/** The drawer's first three sections, field for field, so the form lands
 *  where its placeholders stood; the rest sits below the fold. */
function DetailSkeleton() {
  return (
    <div className="space-y-4">
      <DrawerSection first label="Identity">
        <FieldGrid>
          <FieldSkeleton control="h-8" />
          <FieldSkeleton control="h-8" />
        </FieldGrid>
        <div className="mt-3">
          <FieldSkeleton control="h-[60px]" />
        </div>
      </DrawerSection>
      <DrawerSection label="Prompt">
        <FieldSkeleton control="h-[170px]" />
        <Skeleton className="mt-1 h-3 w-40" />
      </DrawerSection>
      <DrawerSection label="Execution">
        <FieldGrid cols={3}>
          <FieldSkeleton control="h-8" />
          <FieldSkeleton control="h-8" />
          <FieldSkeleton control="h-8" />
        </FieldGrid>
        <Skeleton className="mt-3 h-9 w-full" />
        <Skeleton className="mt-3 h-9 w-full" />
      </DrawerSection>
    </div>
  )
}

/** What a 409 on either PATCH tells the person: the API's own sentence,
 *  then what the drawer did about it. */
function conflictNotice(e: ApiError): string {
  return `${e.message || 'This board changed since you opened it.'} Reloaded the current configuration below; redo your changes and save again.`
}

export function BoardDrawer({
  boardId,
  onClose,
  onSaved,
}: {
  boardId: number | null
  onClose: () => void
  onSaved: (board: ManagedBoard) => void
}) {
  const [loaded, setLoaded] = useState<ManagedBoard | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [saving, setSaving] = useState(false)
  const [conflict, setConflict] = useState<string | null>(null)
  const [publishing, setPublishing] = useState(false)

  // The board the drawer shows now. A read of one opened before it
  // answers late, and must not put that board under this one's id.
  const current = useRef(boardId)
  current.current = boardId
  const load = useCallback((id: number) => {
    setLoadFailed(false)
    req<ManagedBoard>(`${BASE_PATH}/admin/api/managed-boards/${id}`)
      .then((b) => {
        if (current.current !== id) return
        setLoaded(b)
        setDraft(draftFrom(b))
      })
      .catch(() => {
        if (current.current === id) setLoadFailed(true)
      })
  }, [])

  useEffect(() => {
    if (boardId === null) return
    setLoaded(null)
    setDraft(null)
    setConflict(null)
    load(boardId)
  }, [boardId, load])

  const dirty = useMemo(() => {
    if (!loaded || !draft) return false
    return Object.keys(diffPatch(loaded, draft)).length > 0
  }, [loaded, draft])

  const save = useCallback(() => {
    if (!loaded || !draft || boardId === null) return
    const changed = diffPatch(loaded, draft)
    if (Object.keys(changed).length === 0) return
    setSaving(true)
    // The revision and the changes are this board's: write to its id.
    patch(loaded.id, { expected_revision: loaded.revision, ...changed })
      .then((fresh) => {
        onSaved(fresh)
        toast.success('Saved.')
        if (current.current !== fresh.id) return
        setLoaded(fresh)
        setDraft(draftFrom(fresh))
        setConflict(null)
      })
      .catch((e: ApiError) => {
        if (e.status === 409) {
          // The point of expected_revision: never retry, never overwrite
          // what changed underneath. Reload the truth and say so; the
          // person redoes their edit against the board shown below.
          if (current.current !== loaded.id) return
          setConflict(conflictNotice(e))
          load(loaded.id)
        } else {
          toast.error(`could not save: ${e.message}`)
        }
      })
      .finally(() => setSaving(false))
  }, [loaded, draft, boardId, load, onSaved])

  const togglePublished = useCallback(
    (next: boolean) => {
      if (!loaded || boardId === null) return
      setPublishing(true)
      patch(loaded.id, {
        expected_revision: loaded.revision,
        published: next,
      })
        .then((fresh) => {
          onSaved(fresh)
          toast.success(next ? 'Published.' : 'Unpublished.')
          if (current.current !== fresh.id) return
          // Only `published`/`revision` moved; the rest of the draft is
          // still what the person is mid-editing, so it is left alone.
          setLoaded(fresh)
          setConflict(null)
        })
        .catch((e: ApiError) => {
          if (e.status === 409) {
            if (current.current !== loaded.id) return
            setConflict(conflictNotice(e))
            load(loaded.id)
          } else {
            toast.error(
              `could not ${next ? 'publish' : 'unpublish'}: ${e.message}`,
            )
          }
        })
        .finally(() => setPublishing(false))
    },
    [loaded, boardId, load, onSaved],
  )

  const copyLink = useCallback(() => {
    if (!loaded) return
    if (!loaded.published) {
      toast.error('Not published yet; this link would not resolve.')
      return
    }
    const url = `${window.location.origin}${BASE_PATH}/lists/${loaded.slug}`
    navigator.clipboard
      .writeText(url)
      .then(() => toast.success('Link copied.'))
      .catch(() => toast.error('could not copy the link'))
  }, [loaded])

  return (
    <Drawer
      open={boardId !== null}
      onClose={onClose}
      title={
        <span className="flex items-center gap-2">
          <span className="font-mono text-sm text-[var(--x-ink)]">
            {loaded?.slug ?? ''}
          </span>
          {loaded && (
            <Tag tone={loaded.published ? 'good' : 'quiet'}>
              {loaded.published ? 'published' : 'draft'}
            </Tag>
          )}
        </span>
      }
    >
      {loadFailed && <LoadState state="error" noun="this board" />}
      {!loadFailed && (!loaded || !draft) && <DetailSkeleton />}
      {!loadFailed && loaded && draft && (
        <div className="space-y-4">
          {conflict && (
            <Notice
              tone="warn"
              actions={
                <Btn
                  size="sm"
                  variant="outline"
                  onClick={() => setConflict(null)}
                >
                  Dismiss
                </Btn>
              }
            >
              {conflict}
            </Notice>
          )}

          <DrawerSection first label="Identity">
            <FieldGrid>
              <LabeledField label="Slug" htmlFor="mb-slug">
                <Input
                  id="mb-slug"
                  className="w-full"
                  value={draft.slug}
                  onChange={(e) => setDraft({ ...draft, slug: e.target.value })}
                />
              </LabeledField>
              <LabeledField label="Name" htmlFor="mb-name">
                <Input
                  id="mb-name"
                  className="w-full"
                  value={draft.name}
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                />
              </LabeledField>
            </FieldGrid>
            <LabeledField
              label="Description"
              htmlFor="mb-description"
              className="mt-3"
            >
              <TextArea
                id="mb-description"
                rows={2}
                className="w-full"
                value={draft.description}
                onChange={(e) =>
                  setDraft({ ...draft, description: e.target.value })
                }
              />
            </LabeledField>
          </DrawerSection>

          <DrawerSection label="Prompt">
            <LabeledField label="Filter prompt" htmlFor="mb-prompt">
              <TextArea
                id="mb-prompt"
                rows={8}
                className="w-full font-mono text-xs"
                value={draft.prompt}
                onChange={(e) => setDraft({ ...draft, prompt: e.target.value })}
              />
            </LabeledField>
            <SubLine className="mt-1">hash {loaded.prompt_hash}</SubLine>
          </DrawerSection>

          <DrawerSection label="Execution">
            <FieldGrid cols={3}>
              <LabeledField label="Requested model" htmlFor="mb-model">
                <Input
                  id="mb-model"
                  className="w-full"
                  value={draft.requestedModel}
                  onChange={(e) =>
                    setDraft({ ...draft, requestedModel: e.target.value })
                  }
                />
              </LabeledField>
              <LabeledField
                label="Execution mode"
                htmlFor="mb-mode"
                hint="The exact mode string the API expects, e.g. reuse."
              >
                <Input
                  id="mb-mode"
                  className="w-full"
                  value={draft.executionMode}
                  onChange={(e) =>
                    setDraft({ ...draft, executionMode: e.target.value })
                  }
                />
              </LabeledField>
              <LabeledField label="On ambiguous" htmlFor="mb-ambiguous">
                <Input
                  id="mb-ambiguous"
                  className="w-full"
                  value={draft.onAmbiguous}
                  onChange={(e) =>
                    setDraft({ ...draft, onAmbiguous: e.target.value })
                  }
                />
              </LabeledField>
            </FieldGrid>
            <SwitchRow
              className="mt-3"
              checked={draft.failClosed}
              onChange={(v) => setDraft({ ...draft, failClosed: v })}
              label="Fail closed"
              description="Refuse candidates rather than let an ambiguous verdict through."
            />
            <SwitchRow
              className="mt-3"
              checked={draft.bypassSponsorship}
              onChange={(v) => setDraft({ ...draft, bypassSponsorship: v })}
              label="Show citizenship or clearance roles"
              description="Admit postings rejected for requiring citizenship, a clearance or ITAR. Closed postings stay out."
            />
          </DrawerSection>

          <DrawerSection label="Criteria">
            <FieldGrid>
              <LabeledField label="Posted after" htmlFor="mb-posted-after">
                <Input
                  id="mb-posted-after"
                  type="date"
                  className="w-full"
                  value={draft.datePostedAfter}
                  onChange={(e) =>
                    setDraft({ ...draft, datePostedAfter: e.target.value })
                  }
                />
              </LabeledField>
              <LabeledField label="Max age (days)" htmlFor="mb-max-age">
                <Input
                  id="mb-max-age"
                  type="number"
                  min={1}
                  max={365}
                  step={1}
                  className="w-full"
                  value={draft.maxAgeDays}
                  onChange={(e) =>
                    setDraft({ ...draft, maxAgeDays: e.target.value })
                  }
                />
              </LabeledField>
            </FieldGrid>
            <FieldGrid className="mt-3">
              <LabeledField
                label="Excluded locations"
                htmlFor="mb-excluded"
                hint="Comma separated."
              >
                <TextArea
                  id="mb-excluded"
                  rows={2}
                  className="w-full"
                  value={draft.excludedLocations}
                  onChange={(e) =>
                    setDraft({ ...draft, excludedLocations: e.target.value })
                  }
                />
              </LabeledField>
              <LabeledField
                label="Included locations"
                htmlFor="mb-included"
                hint="Comma separated."
              >
                <TextArea
                  id="mb-included"
                  rows={2}
                  className="w-full"
                  value={draft.includedLocations}
                  onChange={(e) =>
                    setDraft({ ...draft, includedLocations: e.target.value })
                  }
                />
              </LabeledField>
            </FieldGrid>
          </DrawerSection>

          <DrawerSection label="Sources">
            <LabeledField
              label="Source names"
              htmlFor="mb-sources"
              hint="Comma separated."
            >
              <TextArea
                id="mb-sources"
                rows={2}
                className="w-full"
                value={draft.sources}
                onChange={(e) =>
                  setDraft({ ...draft, sources: e.target.value })
                }
              />
            </LabeledField>
          </DrawerSection>

          <DrawerSection label="Publication">
            <SwitchRow
              checked={loaded.published}
              onChange={togglePublished}
              disabled={publishing}
              label="Published"
              description="A published board is served at its public link; unpublishing takes it down without deleting it."
            />
            <div className="mt-2">
              <Btn variant="outline" size="sm" onClick={copyLink}>
                <Copy className="h-3.5 w-3.5" strokeWidth={1.5} />
                Copy public link
              </Btn>
            </div>
            <FieldGrid cols={3} className="mt-3">
              <Field
                label="Published at"
                value={
                  loaded.published_at ? fmtDateTime(loaded.published_at) : ''
                }
              />
              <Field
                label="Unpublished at"
                value={
                  loaded.unpublished_at
                    ? fmtDateTime(loaded.unpublished_at)
                    : ''
                }
              />
              <Field label="Revision" value={String(loaded.revision)} />
            </FieldGrid>
          </DrawerSection>

          <RunPanel boardId={loaded.id} />
          <CostPanel boardId={loaded.id} />

          <div className="flex flex-wrap justify-end gap-2 border-t border-[var(--x-hair)] pt-4">
            <Btn variant="outline" onClick={onClose}>
              Close
            </Btn>
            <Btn variant="primary" disabled={!dirty || saving} onClick={save}>
              <BusyLabel busy={saving} idle="Save" active="Saving…" />
            </Btn>
          </div>
        </div>
      )}
    </Drawer>
  )
}
