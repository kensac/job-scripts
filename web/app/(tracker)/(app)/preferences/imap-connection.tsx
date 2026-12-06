'use client'

import { useTranslations } from 'next-intl'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  Input,
  LabeledField,
  Notice,
  Skeleton,
  Tag,
} from '@/app/admin/ui/kit'
import { formatDate } from '@/lib/date'
import { call } from '@/lib/jobs/tracker/client/request'
import { TrackerApiError } from '@/lib/jobs/tracker/types'
import { SettingRow } from '../../components/setting-row'

type Security = 'tls' | 'starttls'

/** GET /user/imap/status, the fields this row renders. Never the password. */
interface ImapStatus {
  connected: boolean
  state:
    | 'not_connected'
    | 'auth_failed'
    | 'unreachable'
    | 'folder_failed'
    | 'resyncing'
    | 'backfilling'
    | 'pending'
    | 'ok'
  host: string | null
  username: string | null
  connected_at: string | null
  error: string | null
}

/** POST /user/imap/test: what the server lists, and what is read by default. */
interface ImapProbe {
  folders: { name: string }[]
  default_folders: string[]
}

interface Credentials {
  host: string
  port: number
  security: Security
  username: string
  password: string
}

// The port each mode is served on almost everywhere. The form follows the
// mode until the person types a port of their own.
const DEFAULT_PORT: Record<Security, number> = { tls: 993, starttls: 143 }

// Refusals the API names (api.routers.imap); each says which field to fix.
const REFUSAL_KEY = {
  IMAP_HOST_REFUSED: 'refusal.IMAP_HOST_REFUSED',
  IMAP_AUTH_FAILED: 'refusal.IMAP_AUTH_FAILED',
  IMAP_FOLDER_MISSING: 'refusal.IMAP_FOLDER_MISSING',
  IMAP_TLS_UNAVAILABLE: 'refusal.IMAP_TLS_UNAVAILABLE',
  IMAP_UNREACHABLE: 'refusal.IMAP_UNREACHABLE',
} as const

function refusalKey(code: string) {
  return Object.hasOwn(REFUSAL_KEY, code)
    ? REFUSAL_KEY[code as keyof typeof REFUSAL_KEY]
    : null
}

const STATE_KEY = {
  not_connected: 'state.not_connected',
  auth_failed: 'state.auth_failed',
  unreachable: 'state.unreachable',
  folder_failed: 'state.folder_failed',
  resyncing: 'state.resyncing',
  backfilling: 'state.backfilling',
  pending: 'state.pending',
  ok: 'state.ok',
} as const satisfies Record<ImapStatus['state'], string>

type Loaded =
  | { state: 'loading' }
  | { state: 'error' }
  | { state: 'loaded'; status: ImapStatus }

/**
 * A mailbox read over IMAP, for any provider that offers an app password,
 * beside the Gmail row. The form tests the login before it connects, and
 * connecting checks it again, so a mailbox that cannot be read is refused
 * here rather than found later by a sync. The password lives only in this
 * form's state until it is sent, and is cleared once it is stored.
 */
export function ImapConnection() {
  const t = useTranslations('Imap')
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' })
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)

  const read = () =>
    call<ImapStatus>('GET', '/user/imap/status').then(
      (status) => setLoaded({ state: 'loaded', status }),
      () => setLoaded({ state: 'error' }),
    )

  useEffect(() => {
    read()
  }, [])

  if (loaded.state === 'error') {
    return <SettingRow title={t('title')} description={t('loadFailed')} />
  }
  if (loaded.state === 'loading') {
    return (
      <SettingRow
        title={t('title')}
        description={t('description')}
        control={<Skeleton className="h-8 w-32" />}
      />
    )
  }

  const { status } = loaded
  const form = editing && (
    <ImapForm
      onCancel={() => setEditing(false)}
      onConnected={(next) => {
        setEditing(false)
        setLoaded({ state: 'loaded', status: next })
        toast.success(t('connected'))
      }}
    />
  )

  if (!status.connected) {
    return (
      <SettingRow
        title={t('title')}
        description={t('description')}
        control={
          !editing && (
            <Btn variant="primary" onClick={() => setEditing(true)}>
              {t('connect')}
            </Btn>
          )
        }
      >
        {form}
      </SettingRow>
    )
  }

  const failing =
    status.state === 'auth_failed' ||
    status.state === 'unreachable' ||
    status.state === 'folder_failed'
  return (
    <SettingRow
      title={t('title')}
      description={
        <>
          <Tag tone={failing ? 'danger' : 'good'}>
            {t(STATE_KEY[status.state])}
          </Tag>{' '}
          <span className="text-[var(--x-ink)]">
            {t('account', {
              username: status.username ?? '',
              host: status.host ?? '',
            })}
          </span>
          {status.connected_at && (
            <span className="tabular-nums">
              {' '}
              {t('since', { date: formatDate(status.connected_at) })}
            </span>
          )}
        </>
      }
      control={
        !editing && (
          <>
            <Btn variant="outline" onClick={() => setEditing(true)}>
              {t('replace')}
            </Btn>
            <ConfirmBtn
              variant="outline"
              className="text-[var(--x-danger)]"
              confirm={t('disconnectConfirm')}
              disabled={busy}
              onConfirm={() => {
                setBusy(true)
                call('DELETE', '/user/imap')
                  .then(read)
                  .catch(() => toast.error(t('disconnectFailed')))
                  .finally(() => setBusy(false))
              }}
            >
              {t('disconnect')}
            </ConfirmBtn>
          </>
        )
      }
    >
      {failing && status.error && !editing && (
        <Notice tone="warn" className="mt-3">
          {t('serverSaid', { error: status.error })}
        </Notice>
      )}
      {form}
    </SettingRow>
  )
}

function ImapForm({
  onCancel,
  onConnected,
}: {
  onCancel: () => void
  onConnected: (status: ImapStatus) => void
}) {
  const t = useTranslations('Imap')
  const [host, setHost] = useState('')
  const [security, setSecurity] = useState<Security>('tls')
  const [port, setPort] = useState<string>(String(DEFAULT_PORT.tls))
  const [portTyped, setPortTyped] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState<'test' | 'connect' | null>(null)
  const [result, setResult] = useState<
    { tone: 'good'; text: string } | { tone: 'danger'; text: string } | null
  >(null)

  const credentials = (): Credentials => ({
    host: host.trim(),
    port: Number(port),
    security,
    username: username.trim(),
    password,
  })

  // The API's sentence carries the server's own words (never the
  // password); the lead says which field to look at.
  const refusalText = (e: unknown): string => {
    if (e instanceof TrackerApiError) {
      const key = refusalKey(e.code)
      const lead = key ? t(key) : t('failed')
      return t('refusalDetail', { lead, detail: e.message })
    }
    return t('failed')
  }

  const run = async (kind: 'test' | 'connect') => {
    setBusy(kind)
    setResult(null)
    try {
      if (kind === 'test') {
        const probe = await call<ImapProbe>(
          'POST',
          '/user/imap/test',
          credentials(),
        )
        setResult({
          tone: 'good',
          text: t('testPassed', {
            count: probe.folders.length,
            folders: probe.default_folders.join(', '),
          }),
        })
      } else {
        const status = await call<ImapStatus>(
          'POST',
          '/user/imap',
          credentials(),
        )
        setPassword('')
        onConnected(status)
      }
    } catch (e) {
      setResult({ tone: 'danger', text: refusalText(e) })
    } finally {
      setBusy(null)
    }
  }

  return (
    <form
      className="mt-3 grid max-w-xl gap-3 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault()
        run('connect')
      }}
    >
      <LabeledField
        label={t('field.host')}
        htmlFor="imap-host"
        hint={t('hint.host')}
        className="sm:col-span-2"
      >
        <Input
          id="imap-host"
          required
          autoComplete="off"
          spellCheck={false}
          placeholder="imap.example.com"
          value={host}
          onChange={(e) => setHost(e.target.value)}
        />
      </LabeledField>
      <LabeledField label={t('field.security')} htmlFor="imap-security">
        <select
          id="imap-security"
          className="h-8 w-full rounded border border-[var(--x-hair)] bg-transparent px-2 text-sm text-[var(--x-ink)]"
          value={security}
          onChange={(e) => {
            const next = e.target.value as Security
            setSecurity(next)
            if (!portTyped) setPort(String(DEFAULT_PORT[next]))
          }}
        >
          <option value="tls">{t('security.tls')}</option>
          <option value="starttls">{t('security.starttls')}</option>
        </select>
      </LabeledField>
      <LabeledField label={t('field.port')} htmlFor="imap-port">
        <Input
          id="imap-port"
          type="number"
          inputMode="numeric"
          required
          min={1}
          max={65535}
          value={port}
          onChange={(e) => {
            setPortTyped(true)
            setPort(e.target.value)
          }}
        />
      </LabeledField>
      <LabeledField label={t('field.username')} htmlFor="imap-username">
        <Input
          id="imap-username"
          required
          autoComplete="off"
          spellCheck={false}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
      </LabeledField>
      <LabeledField
        label={t('field.password')}
        htmlFor="imap-password"
        hint={t('hint.password')}
      >
        <Input
          id="imap-password"
          type="password"
          required
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </LabeledField>
      {result && (
        <Notice tone={result.tone} className="sm:col-span-2">
          {result.text}
        </Notice>
      )}
      <div className="flex flex-wrap gap-2 sm:col-span-2">
        <Btn
          type="button"
          variant="outline"
          disabled={busy !== null}
          onClick={(e) => {
            // The browser's own checks first, so a test never sends a
            // half-filled form.
            const form = e.currentTarget.form
            if (form && !form.reportValidity()) return
            run('test')
          }}
        >
          {busy === 'test' ? t('testing') : t('test')}
        </Btn>
        <Btn type="submit" variant="primary" disabled={busy !== null}>
          {busy === 'connect' ? t('connecting') : t('save')}
        </Btn>
        <Btn
          type="button"
          variant="ghost"
          disabled={busy !== null}
          onClick={onCancel}
        >
          {t('cancel')}
        </Btn>
      </div>
    </form>
  )
}
