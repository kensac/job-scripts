'use client'

import { CircleAlert, CircleCheck, CircleDashed } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { useCallback, useEffect, useState } from 'react'
import { call } from '@/lib/jobs/tracker/client/request'
import {
  Btn,
  LoadState,
  Notice,
  PageHeader,
  Panel,
  RefreshButton,
  SectionLabel,
  Skeleton,
  Tag,
} from '../ui/kit'

/** GET /v1/admin/setup (api/routers/admin/setup.py). */
export type SetupKey =
  | 'public_url'
  | 'worker'
  | 'model_key'
  | 'spend_cap'
  | 'sources'
  | 'following'
  | 'mail'
  | 'mailbox'
  | 'extension'
  | 'browser'
  | 'embeddings'

export interface SetupItem {
  key: SetupKey
  status: 'done' | 'todo' | 'attention'
  required: boolean
  where: 'environment' | 'admin' | 'account'
  detail: string
  fix: string | null
  href: string | null
}

export interface InstanceSetup {
  ready: boolean
  items: SetupItem[]
}

type Load =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'loaded'; setup: InstanceSetup }

function StatusIcon({ status }: { status: SetupItem['status'] }) {
  const t = useTranslations('Setup.status')
  const Icon =
    status === 'done'
      ? CircleCheck
      : status === 'attention'
        ? CircleAlert
        : CircleDashed
  return (
    <Icon
      role="img"
      aria-label={t(status)}
      className={
        status === 'done'
          ? 'mt-0.5 size-4 shrink-0 text-[var(--x-good)]'
          : status === 'attention'
            ? 'mt-0.5 size-4 shrink-0 text-[var(--x-warn)]'
            : 'mt-0.5 size-4 shrink-0 text-[var(--x-ash)]'
      }
    />
  )
}

/** The starter catalog's one-step add, offered where the instance has no
 *  source yet (POST /v1/admin/sources/starter-catalog). */
function StarterCatalog({ onAdded }: { onAdded: () => void }) {
  const t = useTranslations('Setup.starter')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const add = async () => {
    setBusy(true)
    setFailed(null)
    try {
      await call('POST', '/admin/sources/starter-catalog')
      onAdded()
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Btn size="sm" variant="primary" disabled={busy} onClick={add}>
        {busy ? t('busy') : t('action')}
      </Btn>
      {failed !== null && (
        <Notice tone="danger" className="basis-full">
          {t('failed', { reason: failed })}
        </Notice>
      )}
    </>
  )
}

function ItemRow({
  item,
  onChanged,
}: {
  item: SetupItem
  onChanged: () => void
}) {
  const t = useTranslations('Setup')
  const title = useTranslations('Setup.items')
  const where = useTranslations('Setup.where')
  const done = item.status === 'done'
  return (
    <li className="flex gap-3 px-4 py-3">
      <StatusIcon status={item.status} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-[var(--x-ink)]">{title(item.key)}</span>
          {!done && <Tag tone="quiet">{where(item.where)}</Tag>}
        </div>
        <p className="mt-1 text-xs leading-relaxed text-[var(--x-slate)]">
          {item.detail}
        </p>
        {item.fix !== null && (
          <p className="mt-1 text-xs leading-relaxed break-words text-[var(--x-ink)]">
            {item.fix}
          </p>
        )}
        {(item.href !== null ||
          (item.key === 'sources' && item.status === 'todo')) && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {item.key === 'sources' && item.status === 'todo' && (
              <StarterCatalog onAdded={onChanged} />
            )}
            {item.href !== null && (
              <Btn
                size="sm"
                variant={done ? 'ghost' : 'outline'}
                href={item.href}
              >
                {done ? t('view') : t('open')}
              </Btn>
            )}
          </div>
        )}
      </div>
    </li>
  )
}

function Group({
  label,
  items,
  onChanged,
}: {
  label: string
  items: SetupItem[]
  onChanged: () => void
}) {
  return (
    <Panel flush>
      <div className="border-b border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-2">
        <SectionLabel>{label}</SectionLabel>
      </div>
      <ul className="divide-y divide-[var(--x-hair)]">
        {items.map((item) => (
          <ItemRow key={item.key} item={item} onChanged={onChanged} />
        ))}
      </ul>
    </Panel>
  )
}

/**
 * What this instance still needs, from GET /v1/admin/setup. The server
 * decides each item's state and says how to fix it; this renders that and
 * nothing more, so a rule changed in the API is right here at once.
 */
export function SetupChecklist() {
  const t = useTranslations('Setup')
  const [load, setLoad] = useState<Load>({ kind: 'loading' })
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision((r) => r + 1), [])

  useEffect(() => {
    let stale = false
    setBusy(true)
    call<InstanceSetup>('GET', '/admin/setup')
      .then((setup) => {
        if (!stale) setLoad({ kind: 'loaded', setup })
      })
      .catch((e: unknown) => {
        if (!stale)
          setLoad({
            kind: 'error',
            message: e instanceof Error ? e.message : String(e),
          })
      })
      .finally(() => {
        if (!stale) setBusy(false)
      })
    return () => {
      stale = true
    }
  }, [revision])

  const header = (
    <PageHeader
      title={t('title')}
      description={t('description')}
      actions={<RefreshButton onClick={refresh} loading={busy} />}
    />
  )

  if (load.kind === 'loading') {
    return (
      <div>
        {header}
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }
  if (load.kind === 'error') {
    return (
      <div>
        {header}
        <LoadState
          state="error"
          noun={t('noun')}
          detail={load.message}
          onRetry={refresh}
        />
      </div>
    )
  }

  const { setup } = load
  const required = setup.items.filter((i) => i.required)
  const optional = setup.items.filter((i) => !i.required)
  const left = required.filter((i) => i.status !== 'done').length
  return (
    <div className="space-y-4">
      {header}
      {setup.ready ? (
        <Notice tone="good">{t('ready')}</Notice>
      ) : (
        <Notice tone="accent">{t('left', { count: left })}</Notice>
      )}
      <Group label={t('required')} items={required} onChanged={refresh} />
      <Group label={t('optional')} items={optional} onChanged={refresh} />
    </div>
  )
}
