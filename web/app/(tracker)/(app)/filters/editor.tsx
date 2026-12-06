'use client'

import { useCallback, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { toast } from 'sonner'
import { Btn, ConfirmBtn, Input, SubLine, TextArea } from '@/app/admin/ui/kit'
import {
  createFilter,
  improvePrompt,
  updateFilter,
} from '@/lib/jobs/tracker/client'
import type { JobFilter, RunBlocked } from '@/lib/jobs/tracker/types'

/**
 * The editor for one filter's name and description, inline in its card,
 * or at the top of the list for a new one (`filter` null).
 */
export function FilterEditor({
  filter: editing,
  onSaved,
  onClose: closeEditor,
}: {
  filter: JobFilter | null
  onSaved: (
    f: JobFilter,
    taskId: string | null,
    block: RunBlocked,
    message?: string | null,
  ) => void
  onClose: () => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [name, setName] = useState(editing?.name ?? '')
  const [prompt, setPrompt] = useState(editing?.prompt ?? '')
  const [preview, setPreview] = useState<{
    improved: string
    rationale: string
  } | null>(null)

  const save = useCallback(() => {
    if (!name.trim() || !prompt.trim()) {
      toast('Give the filter a name and a description.')
      return
    }
    setBusy('save')
    ;(editing
      ? updateFilter(editing.id, { name, prompt }).then((r) =>
          onSaved(
            { ...editing, name, prompt },
            r.task_id,
            r.run_blocked,
            r.run_blocked_message,
          ),
        )
      : createFilter(name, prompt).then((r) =>
          onSaved(r, r.task_id, r.run_blocked, r.run_blocked_message),
        )
    )
      .catch((e: unknown) => {
        const err = e as { code?: string; message?: string }
        // The server's own message wins whenever it gave one; "request
        // failed (…)" is the client's own placeholder, not something the
        // server said, so it falls through to the generic sentences below.
        const served =
          err.message && !/^request failed/.test(err.message)
            ? err.message
            : null
        toast.error(
          err.code === 'ONE_FILTER'
            ? (served ?? 'One filter runs at a time; turn the other off first.')
            : (served ?? 'could not save the filter'),
        )
      })
      .finally(() => setBusy(null))
  }, [name, prompt, editing, onSaved])

  const improve = useCallback(() => {
    if (!prompt.trim()) return
    setBusy('improve')
    improvePrompt(prompt)
      .then(setPreview)
      .catch(() => toast.error('could not improve the prompt'))
      .finally(() => setBusy(null))
  }, [prompt])

  // Cancel discards a typed prompt outright unless the draft still matches
  // what is actually saved (nothing to lose for a fresh, untouched "new
  // filter" editor, or a reopened editor nobody has touched yet).
  const editorDirty = editing
    ? name !== editing.name || prompt !== editing.prompt
    : name.trim() !== '' || prompt.trim() !== ''

  return (
    <div className="mt-3 rounded border border-[var(--x-accent-line)] bg-[var(--x-accent-wash)] p-3">
      <Input
        aria-label="Filter name"
        className="w-full"
        placeholder="Name, e.g. Backend roles near NYC"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <TextArea
        aria-label="Filter description"
        className="mt-2 h-56 w-full"
        placeholder="Describe what you want in plain English. Example: backend or infrastructure roles for a 2026 grad, US remote or NYC, no clearance requirements."
        value={prompt}
        onChange={(e) => {
          setPrompt(e.target.value)
          setPreview(null)
        }}
      />
      <SubLine className="mt-1 text-right tabular-nums">
        {prompt.length} characters
      </SubLine>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Btn variant="primary" onClick={save} disabled={busy !== null}>
          {busy === 'save' ? 'Saving…' : 'Save filter'}
        </Btn>
        <Btn
          variant="outline"
          title="Let the AI tighten your description; you approve before anything changes"
          onClick={improve}
          disabled={busy !== null || !prompt.trim()}
        >
          <Sparkles className="h-3.5 w-3.5" strokeWidth={1.5} />
          {busy === 'improve' ? 'Thinking…' : 'Improve with AI'}
        </Btn>
        {editorDirty ? (
          <ConfirmBtn
            variant="ghost"
            confirm="Discard your changes?"
            onConfirm={closeEditor}
          >
            Cancel
          </ConfirmBtn>
        ) : (
          <Btn variant="ghost" onClick={closeEditor}>
            Cancel
          </Btn>
        )}
      </div>
      {preview && (
        <div className="mt-3 rounded bg-[var(--x-wash)] p-3 text-sm">
          <p className="text-[var(--x-ink)]">Suggested rewrite</p>
          <p className="mt-1 whitespace-pre-wrap text-[var(--x-slate)]">
            {preview.improved}
          </p>
          <p className="mt-2 text-xs text-[var(--x-slate)]">
            Why: {preview.rationale}
          </p>
          <div className="mt-2 flex gap-1.5">
            <Btn
              variant="outline"
              onClick={() => {
                setPrompt(preview.improved)
                setPreview(null)
              }}
            >
              Use this
            </Btn>
            <Btn variant="ghost" onClick={() => setPreview(null)}>
              Keep mine
            </Btn>
          </div>
        </div>
      )}
    </div>
  )
}
