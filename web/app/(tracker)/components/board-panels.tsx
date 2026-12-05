'use client'

import { useState } from 'react'
import { toast } from 'sonner'
import { Btn, Input, Menu, TextArea } from '@/app/admin/ui/kit'
import { reportJob, uploadUrls } from '@/lib/jobs/tracker/client'
import type { JobRow, ReportKind } from '@/lib/jobs/tracker/types'

/** The board's "Add jobs" panel: paste posting links, queue them. */
export function AddLinksPanel({
  onClose,
  onQueued,
}: {
  onClose: () => void
  onQueued: () => void
}) {
  const [text, setText] = useState('')
  const [uploading, setUploading] = useState(false)

  const submit = () => {
    const urls = text
      .split(/\s+/)
      .map((u) => u.trim())
      .filter((u) => u.startsWith('http'))
    if (urls.length === 0) {
      toast('Paste one job posting link per line.')
      return
    }
    setUploading(true)
    uploadUrls(urls)
      .then(({ accepted, rejected }) => {
        // The server can refuse individual URLs (SSRF guard, bad scheme);
        // claiming those were queued would be a lie the user acts on.
        if (accepted.length > 0) {
          toast.success(
            `${accepted.length} link${accepted.length === 1 ? '' : 's'} queued. Rows appear as the details are extracted.`,
          )
        }
        for (const r of rejected.slice(0, 3)) {
          toast.error(`Not queued: ${r.url} (${r.error})`)
        }
        if (rejected.length > 3) {
          toast.error(`…and ${rejected.length - 3} more links were refused.`)
        }
        if (rejected.length === 0) {
          onClose()
        } else {
          // Keep the refused links in the box so they can be fixed.
          setText(rejected.map((r) => r.url).join('\n'))
        }
        onQueued()
      })
      .catch(() => toast.error('upload failed'))
      .finally(() => setUploading(false))
  }

  return (
    <div className="border-b border-[var(--x-hair)] px-3 py-3">
      <p className="mb-2 text-sm text-[var(--x-slate)]">
        Paste job posting links, one per line. The tracker fetches each page and
        fills in the company, role, and location for you; new rows show up at
        the top while that runs.
      </p>
      <TextArea
        aria-label="Job posting links"
        className="h-24 w-full font-mono text-xs"
        placeholder="https://boards.example.com/jobs/1234"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="mt-2 flex gap-1.5">
        <Btn variant="primary" onClick={submit} disabled={uploading}>
          {uploading ? 'Queueing…' : 'Add to tracker'}
        </Btn>
        <Btn variant="ghost" onClick={onClose}>
          Cancel
        </Btn>
      </div>
    </div>
  )
}

/** "Report bad data" for one row, opened from the row's flag button. */
export function ReportJobPanel({
  job,
  kinds,
  onClose,
}: {
  job: JobRow
  kinds: Array<{ kind: string; label: string }>
  onClose: () => void
}) {
  const [kind, setKind] = useState<ReportKind>('wrong_data')
  const [message, setMessage] = useState('')
  const [company, setCompany] = useState('')
  const [title, setTitle] = useState('')
  const [sending, setSending] = useState(false)

  const send = () => {
    setSending(true)
    const corrections: Record<string, string> = {}
    if (company.trim()) corrections.company = company.trim()
    if (title.trim()) corrections.title = title.trim()
    reportJob(job.job_id, {
      kind,
      message: message.trim(),
      corrections:
        Object.keys(corrections).length > 0 ? corrections : undefined,
    })
      .then(() => {
        toast.success('Thanks, the report is on its way.')
        onClose()
      })
      .catch(() => toast.error('could not send the report'))
      .finally(() => setSending(false))
  }

  return (
    <div className="border-b border-[var(--x-hair)] px-3 py-3">
      <p className="text-sm text-[var(--x-ink)]">
        Report a problem with {job.company || 'Unknown company'} / {job.title}
      </p>
      <p className="mt-1 text-xs text-[var(--x-slate)]">
        This goes to the site owner, who can fix the listing for everyone.
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Menu
          required
          value={kind}
          onChange={(v) => setKind((v as ReportKind) ?? 'wrong_data')}
          placeholder="Details are wrong"
          label="What is wrong"
          options={kinds.map((k) => ({ value: k.kind, label: k.label }))}
        />
        <Input
          aria-label="Correct company name"
          placeholder="correct company (optional)"
          value={company}
          onChange={(e) => setCompany(e.target.value)}
        />
        <Input
          aria-label="Correct role title"
          placeholder="correct role title (optional)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <TextArea
        aria-label="Report details"
        className="mt-2 h-16 w-full"
        placeholder="What should it say instead?"
        value={message}
        onChange={(e) => setMessage(e.target.value)}
      />
      <div className="mt-2 flex gap-1.5">
        <Btn
          variant="primary"
          onClick={send}
          disabled={sending || !message.trim()}
        >
          {sending ? 'Sending…' : 'Send report'}
        </Btn>
        <Btn variant="ghost" onClick={onClose}>
          Cancel
        </Btn>
      </div>
    </div>
  )
}
