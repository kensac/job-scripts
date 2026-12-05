'use client'

import { useTranslations } from 'next-intl'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  Btn,
  Input,
  LabeledField,
  LoadState,
  Notice,
  Panel,
  PanelHead,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'
import {
  AuthError,
  type CurrentSession,
  changePassword,
  session as readSession,
  signOut,
} from '@/lib/identity/client'

const PASSWORD_MIN = 8

type Loaded =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'loaded'; session: CurrentSession }

/**
 * Who is signed in on this browser, signing out, and changing the
 * password. The API owns all three (#1839, #1847); this panel only asks.
 */
export function AccountPanel() {
  const t = useTranslations('Account')
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' })
  const [leaving, setLeaving] = useState(false)

  useEffect(() => {
    let live = true
    readSession().then(
      (s) => live && setLoaded({ state: 'loaded', session: s }),
      (e: unknown) =>
        live &&
        setLoaded({
          state: 'error',
          message: e instanceof Error ? e.message : String(e),
        }),
    )
    return () => {
      live = false
    }
  }, [])

  return (
    <Panel>
      <PanelHead
        title={t('title')}
        actions={
          <Btn
            size="sm"
            disabled={leaving}
            onClick={async () => {
              setLeaving(true)
              try {
                await signOut()
                // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load on purpose: no state of the signed-in app may outlive its session
                window.location.assign(`${BASE_PATH}/auth/sign-in`)
              } catch (e) {
                setLeaving(false)
                toast.error(
                  t('signOutFailed', {
                    reason: e instanceof Error ? e.message : String(e),
                  }),
                )
              }
            }}
          >
            {leaving ? t('signingOut') : t('signOut')}
          </Btn>
        }
      />
      <div className="mt-3 space-y-4">
        {loaded.state === 'loading' && (
          <p className="text-sm text-[var(--x-slate)]">{t('loading')}</p>
        )}
        {loaded.state === 'error' && (
          <LoadState state="error" noun={t('noun')} detail={loaded.message} />
        )}
        {loaded.state === 'loaded' && (
          <p className="text-sm text-[var(--x-ink)]">
            {t('signedInAs', { email: loaded.session.user.email })}
          </p>
        )}
        {loaded.state === 'loaded' && loaded.session.expires_at !== null && (
          <PasswordChange />
        )}
      </div>
    </Panel>
  )
}

/** Changing the password signs every other browser and device out (the
 *  API revokes their sessions and tokens), which the form says first. */
function PasswordChange() {
  const t = useTranslations('Account')
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [noPassword, setNoPassword] = useState(false)

  if (noPassword) {
    return <Notice tone="quiet">{t('password.none')}</Notice>
  }
  return (
    <form
      className="grid max-w-md gap-3"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        setError(null)
        try {
          await changePassword({
            current_password: current,
            new_password: next,
          })
          setCurrent('')
          setNext('')
          toast.success(t('password.changed'))
        } catch (err) {
          if (err instanceof AuthError && err.code === 'NO_PASSWORD') {
            setNoPassword(true)
          } else if (
            err instanceof AuthError &&
            err.code === 'INVALID_CREDENTIALS'
          ) {
            setError(t('password.wrongCurrent'))
          } else {
            setError(err instanceof Error ? err.message : String(err))
          }
        } finally {
          setBusy(false)
        }
      }}
    >
      <p className="text-sm text-[var(--x-slate)]">{t('password.body')}</p>
      <LabeledField label={t('password.current')} htmlFor="current-password">
        <Input
          id="current-password"
          type="password"
          autoComplete="current-password"
          required
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
        />
      </LabeledField>
      <LabeledField
        label={t('password.new')}
        htmlFor="new-password"
        hint={t('password.hint', { min: PASSWORD_MIN })}
      >
        <Input
          id="new-password"
          type="password"
          autoComplete="new-password"
          required
          minLength={PASSWORD_MIN}
          value={next}
          onChange={(e) => setNext(e.target.value)}
        />
      </LabeledField>
      {error && (
        <Notice tone="danger">
          <span role="alert">{error}</span>
        </Notice>
      )}
      <div>
        <Btn type="submit" variant="primary" disabled={busy}>
          {busy ? t('password.busy') : t('password.action')}
        </Btn>
      </div>
    </form>
  )
}
