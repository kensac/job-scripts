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
  deleteAccount,
  identities,
  session as readSession,
  signOut,
} from '@/lib/identity/client'
import { PASSWORD_MIN, useRefusalText } from '@/lib/identity/words'

type Loaded =
  | { state: 'loading' }
  | { state: 'error'; error: unknown }
  | { state: 'loaded'; session: CurrentSession }

/**
 * Who is signed in on this browser, signing out, changing the password and
 * deleting the account. The API owns all of them (#1839, #1847); this panel
 * only asks.
 */
export function AccountPanel() {
  const t = useTranslations('Account')
  const refusal = useRefusalText()
  const [loaded, setLoaded] = useState<Loaded>({ state: 'loading' })
  const [leaving, setLeaving] = useState(false)

  useEffect(() => {
    let live = true
    readSession().then(
      (s) => live && setLoaded({ state: 'loaded', session: s }),
      (error: unknown) => live && setLoaded({ state: 'error', error }),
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
                toast.error(t('signOutFailed', { reason: refusal(e) }))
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
          <LoadState
            state="error"
            noun={t('noun')}
            detail={refusal(loaded.error)}
          />
        )}
        {loaded.state === 'loaded' && (
          <p className="text-sm text-[var(--x-ink)]">
            {t('signedInAs', { email: loaded.session.user.email })}
          </p>
        )}
        {loaded.state === 'loaded' && loaded.session.expires_at !== null && (
          <PasswordChange />
        )}
        {loaded.state === 'loaded' && (
          <DeleteAccount email={loaded.session.user.email} />
        )}
      </div>
    </Panel>
  )
}

/** Changing the password signs every other browser and device out (the
 *  API revokes their sessions and tokens), which the form says first. */
function PasswordChange() {
  const t = useTranslations('Account')
  const refusal = useRefusalText()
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
            setError(refusal(err))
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

/** Deleting the account. The address is typed to confirm; an account with a
 *  password gives it too, and one without must have signed in recently,
 *  which the API checks and says (SIGN_IN_AGAIN). Whether to ask for a
 *  password is read from the account's sign-in methods, not guessed. */
function DeleteAccount({ email }: { email: string }) {
  const t = useTranslations('Account.delete')
  const refusal = useRefusalText()
  const [hasPassword, setHasPassword] = useState<boolean | null>(null)
  const [readFailed, setReadFailed] = useState<unknown>(null)
  const [typed, setTyped] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    identities().then(
      (found) =>
        live && setHasPassword(found.nodes.some((n) => n.kind === 'password')),
      (e: unknown) => live && setReadFailed(e),
    )
    return () => {
      live = false
    }
  }, [])

  const matches = typed.trim().toLowerCase() === email.trim().toLowerCase()
  return (
    <form
      className="grid max-w-md gap-3 border-t border-[var(--x-hair)] pt-4"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        setError(null)
        try {
          await deleteAccount({ email: typed, password })
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load on purpose: nothing of the deleted account may stay on screen
          window.location.assign(`${BASE_PATH}/auth/sign-in`)
        } catch (err) {
          setBusy(false)
          const code = err instanceof AuthError ? err.code : null
          if (code === 'INVALID_CREDENTIALS') setError(t('wrongPassword'))
          else if (code === 'SIGN_IN_AGAIN') setError(t('signInAgain'))
          else if (code === 'LAST_ADMIN') setError(t('lastAdmin'))
          else setError(refusal(err))
        }
      }}
    >
      <h3 className="text-sm font-medium text-[var(--x-ink)]">{t('title')}</h3>
      <p className="text-sm text-[var(--x-slate)]">{t('body')}</p>
      {readFailed !== null && (
        <LoadState
          state="error"
          noun={t('methodsNoun')}
          detail={refusal(readFailed)}
        />
      )}
      {hasPassword !== null && (
        <>
          <LabeledField
            label={t('typeEmail', { email })}
            htmlFor="delete-account-email"
          >
            <Input
              id="delete-account-email"
              type="email"
              autoComplete="off"
              required
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
            />
          </LabeledField>
          {hasPassword && (
            <LabeledField
              label={t('password')}
              htmlFor="delete-account-password"
            >
              <Input
                id="delete-account-password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </LabeledField>
          )}
          {error && (
            <Notice tone="danger">
              <span role="alert">{error}</span>
            </Notice>
          )}
          <div>
            <Btn
              type="submit"
              variant="strong"
              className="bg-[var(--x-danger)] text-[var(--x-on-accent)] hover:bg-[var(--x-danger)]"
              disabled={busy || !matches || (hasPassword && !password)}
            >
              {busy ? t('busy') : t('action')}
            </Btn>
          </div>
        </>
      )}
    </form>
  )
}
