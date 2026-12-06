'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  Notice,
  PageHeader,
  Panel,
  PanelHead,
  Skeleton,
  SwitchRow,
} from '@/app/admin/ui/kit'
import {
  getSettings,
  putSettings,
  runAllFilters,
} from '@/lib/jobs/tracker/client'
import type { TrackerSettings } from '@/lib/jobs/tracker/types'
import { GmailConnection } from '../settings/gmail-connection'
import { ImapConnection } from './imap-connection'
import { AccountPanel } from './account-panel'
import { SettingRow } from '../../components/setting-row'

/** Placeholder for a settings panel: a heading and two rows. */
function PanelSkeleton() {
  return (
    <Panel>
      <Skeleton className="h-5 w-32" />
      <Skeleton className="mt-3 h-4 w-2/3" />
      <Skeleton className="mt-2 h-3 w-1/2" />
      <Skeleton className="mt-4 h-4 w-3/5" />
      <Skeleton className="mt-2 h-3 w-2/5" />
    </Panel>
  )
}

/**
 * What the board shows, what reaches your inbox, and your sign-in. Each
 * setting is one row: what it does, then its control. AI, keys and spend
 * live on AI & keys.
 */
export default function PreferencesPage() {
  const [settings, setSettings] = useState<TrackerSettings | null>(null)
  const [saving, setSaving] = useState(false)
  const [loadFailed, setLoadFailed] = useState(false)
  // A ref, not state: the catch must read it without an impure updater.
  const loadedOnce = useRef(false)
  // A refresh failed after a good load: what is on screen was true once.
  const [stale, setStale] = useState(false)
  // True right after the user un-hides sponsorship-flagged roles, to offer
  // a one-click filter re-run over the newly visible rows.
  const [justRevealed, setJustRevealed] = useState(false)

  const reload = useCallback(() => {
    setLoadFailed(false)
    getSettings()
      .then((s) => {
        loadedOnce.current = true
        setSettings(s)
        setStale(false)
      })
      .catch(() => {
        // Never synthesise settings: a toggle over a value nobody read
        // would write from a fabricated baseline. A failure after a good
        // load keeps what we know and says it may be stale.
        if (loadedOnce.current) setStale(true)
        else setLoadFailed(true)
      })
  }, [])

  useEffect(reload, [reload])

  const save = (
    patch: Partial<
      Pick<TrackerSettings, 'bypass_sponsorship_filter' | 'email_digest'>
    >,
    success: string,
    after?: () => void,
  ) => {
    if (!settings) return
    const before = settings
    setSaving(true)
    // Optimistic so the switch does not lag the click.
    setSettings({ ...settings, ...patch })
    putSettings(patch)
      .then(() => {
        toast.success(success)
        after?.()
        reload()
      })
      .catch(() => {
        setSettings(before)
        toast.error('could not save that setting')
      })
      .finally(() => setSaving(false))
  }

  const hideRestricted = settings ? !settings.bypass_sponsorship_filter : false

  return (
    <div>
      <PageHeader
        title="Preferences"
        description="What your board shows, what reaches your inbox, and your sign-in."
      />

      {loadFailed && (
        <Notice
          tone="danger"
          className="mb-4"
          actions={
            <Btn variant="outline" onClick={reload}>
              Try again
            </Btn>
          }
        >
          Could not load your preferences.
        </Notice>
      )}

      {stale && (
        <Notice tone="warn" className="mb-4">
          Could not refresh these settings just now, so they may be out of date.
          Changes you make are still saved.
        </Notice>
      )}

      <div className="space-y-4">
        {!loadFailed && settings === null && (
          <>
            <PanelSkeleton />
            <PanelSkeleton />
          </>
        )}

        {settings !== null && (
          <>
            <Panel>
              <PanelHead title="Board" />
              <div className="mt-3">
                <SettingRow
                  title="Hide roles that will not sponsor me"
                  description="Hide roles that require citizenship or a clearance, or that say they do not sponsor, along with roles not checked yet. Turn it off and they come back."
                  control={
                    <SwitchRow
                      disabled={saving}
                      checked={hideRestricted}
                      onChange={(on) =>
                        save(
                          { bypass_sponsorship_filter: !on },
                          on
                            ? 'Roles that need citizenship, a clearance, or no sponsorship are now hidden, along with any not yet checked.'
                            : 'Showing everything again, including roles with citizenship or clearance requirements.',
                          () => setJustRevealed(!on),
                        )
                      }
                      label={
                        <span className="sr-only">I need sponsorship</span>
                      }
                    />
                  }
                >
                  {justRevealed && (
                    <Notice
                      tone="accent"
                      className="mt-3"
                      actions={
                        <Btn
                          variant="outline"
                          disabled={saving}
                          onClick={() => {
                            runAllFilters()
                              .then(() =>
                                toast.success(
                                  'Re-checking your whole board in the background.',
                                ),
                              )
                              .catch(() =>
                                toast.error('could not start the run'),
                              )
                          }}
                        >
                          Run my filters over them
                        </Btn>
                      }
                    >
                      The jobs that just reappeared have not been checked by
                      your filters yet.
                    </Notice>
                  )}
                </SettingRow>
                <SettingRow
                  title="Column layout"
                  description={
                    settings.column_layout
                      ? 'Your column order, widths and hidden columns are saved to your account as you change them.'
                      : 'The board shows the default columns. Order, widths and hidden columns save as you change them.'
                  }
                  control={
                    <Btn
                      variant="outline"
                      disabled={!settings.column_layout}
                      onClick={() => {
                        putSettings({ column_layout: null })
                          .then(() => {
                            // This page cannot reach the live grid, so the
                            // change shows on the board's next load.
                            toast.success(
                              'Columns reset to the default layout; the Board shows it on its next load.',
                            )
                            reload()
                          })
                          .catch(() =>
                            toast.error('could not reset the layout'),
                          )
                      }}
                    >
                      <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
                      Reset to default
                    </Btn>
                  }
                />
              </div>
            </Panel>

            <Panel>
              <PanelHead title="Mail" />
              <div className="mt-3">
                <GmailConnection />
                <ImapConnection />
                <SettingRow
                  title="Daily digest"
                  description="One email a morning with new postings that passed your filters, only when there are some. Every email has a one-click unsubscribe."
                  control={
                    <SwitchRow
                      disabled={saving}
                      checked={settings.email_digest ?? false}
                      onChange={(on) =>
                        save(
                          { email_digest: on },
                          on
                            ? 'Daily digest is on. New jobs land in your inbox each morning.'
                            : 'Daily digest is off.',
                        )
                      }
                      label={
                        <span className="sr-only">Email me new jobs daily</span>
                      }
                    />
                  }
                />
              </div>
            </Panel>
          </>
        )}

        <AccountPanel />
      </div>
    </div>
  )
}
