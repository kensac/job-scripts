'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { DownloadCloud, FileUp, Plus } from 'lucide-react'
import { Btn, Hint, Notice, PageHeader, TabRow } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { RequestsTab } from './requests-tab'
import { PullsTab } from './pulls-tab'
import { SourceAnalyticsTab } from '../components/source-analytics'
import { SourcesTab } from './sources-tab'
import { SourceDrawer } from './source-drawer'
import { SourceImportDrawer } from './import-sources'
import { lastPullOf } from './source-ops'
import { useSourceLedger } from './use-source-ledger'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Where jobs come from. The table is the data; editing is an explicit
 * drawer; adding a source is a header action; bundles have their own
 * section. Requests from people for a board to be added are rare (one in
 * the product's life so far), so their tab appears only while one is open,
 * with a notice on the sources tab saying so; a deep link still opens it.
 */
export default function AdminSourcesPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const tabParam = searchParams.get('tab')
  const tab =
    tabParam === 'requests' || tabParam === 'analytics' || tabParam === 'pulls'
      ? tabParam
      : 'sources'
  const setTab = useCallback(
    (t: 'sources' | 'requests' | 'analytics' | 'pulls') => {
      router.push(t === 'sources' ? pathname : `${pathname}?tab=${t}`, {
        scroll: false,
      })
    },
    [router, pathname],
  )
  // Host pacing moved to Diagnostics; a link to the old tab still lands.
  useEffect(() => {
    if (tabParam === 'hosts') router.replace('/admin/hosts')
  }, [tabParam, router])
  // A string, because the honest fallback on an API without a count is
  // "1+", not the length of a page wearing a population's clothes.
  const [openRequests, setOpenRequests] = useState<string | null>(null)
  // A failed count drops the chip and shows the tab, so a request is never
  // hidden behind a count we could not take; null alone would hold the
  // loading placeholder forever.
  const [openRequestsFailed, setOpenRequestsFailed] = useState(false)
  const requestsWaiting =
    openRequests !== null && openRequests !== '0' && !openRequestsFailed
  const showRequests =
    tab === 'requests' || openRequestsFailed || requestsWaiting
  useEffect(() => {
    fetch(`${BASE_PATH}/admin/api/source-requests?status=open&first=1`, {
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(
        (d: {
          nodes?: unknown[]
          total_count?: number | null
          page_info?: { has_next_page?: boolean }
        }) => {
          if (typeof d.total_count === 'number') {
            setOpenRequests(fmtInt(d.total_count))
            return
          }
          // An API without a count: one row and more behind it is "1+".
          const n = Array.isArray(d.nodes) ? d.nodes.length : 0
          setOpenRequests(d.page_info?.has_next_page ? `${n}+` : String(n))
        },
      )
      .catch(() => setOpenRequestsFailed(true))
  }, [])

  const ledger = useSourceLedger(tab)
  const [importing, setImporting] = useState(false)
  const {
    sources,
    busy,
    editing,
    setEditing,
    editingArmedOff,
    setEditingArmedOff,
    deleteBlocked,
    setDeleteBlocked,
    hasIntervals,
    toggleActive,
    pull,
    deleteSource,
    saveFromDrawer,
  } = ledger

  return (
    <div>
      <PageHeader
        title={
          tab === 'requests'
            ? 'Requests'
            : tab === 'analytics'
              ? 'Board analytics'
              : tab === 'pulls'
                ? 'Pulls'
                : 'Sources'
        }
        count={
          tab === 'requests'
            ? openRequests !== null
              ? String(openRequests)
              : undefined
            : tab === 'sources' && sources !== null
              ? // Only where it belongs: "Pulls 751" wore a source count
                // beside a title about pulls.
                fmtInt(sources.length)
              : undefined
        }
        description={
          tab === 'requests' ? (
            'Job boards users asked us to add.'
          ) : tab === 'analytics' ? (
            <>
              What each board supplies and what it is worth.{' '}
              <Hint text="Rates carry the counts behind them, and go quiet when the sample cannot support a number.">
                how rates are judged
              </Hint>
            </>
          ) : tab === 'pulls' ? (
            <>
              What each board delivered over the window: pulls, what they
              fetched and kept, and the catalog rows that were new.{' '}
              <Hint text="A board that pulls green and delivers nothing shows itself here.">
                why this view exists
              </Hint>
            </>
          ) : (
            'The job boards the workers scrape for everyone. Every active source is pulled on its own cadence; click a row to edit or pull it.'
          )
        }
        actions={
          tab === 'sources' ? (
            <>
              <Btn
                variant="outline"
                disabled={busy}
                onClick={() => pull()}
                title="Pull every active source right now"
              >
                <DownloadCloud className="h-3.5 w-3.5" strokeWidth={1.5} /> Pull
                all now
              </Btn>
              <Btn
                variant="outline"
                onClick={() => setImporting(true)}
                title="Add many sources from the board resolver's report"
              >
                <FileUp className="h-3.5 w-3.5" strokeWidth={1.5} /> Import
              </Btn>
              <Btn
                variant="primary"
                onClick={() => {
                  setEditingArmedOff(false)
                  setEditing('new')
                }}
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Add source
              </Btn>
            </>
          ) : undefined
        }
      />

      <div className="mb-4">
        <TabRow
          tabs={[
            {
              label: 'Sources',
              active: tab === 'sources',
              onClick: () => setTab('sources'),
            },
            ...(showRequests
              ? [
                  {
                    label: 'Requests',
                    count: openRequestsFailed ? undefined : openRequests,
                    active: tab === 'requests',
                    onClick: () => setTab('requests'),
                  },
                ]
              : []),
            {
              label: 'Pulls',
              active: tab === 'pulls',
              onClick: () => setTab('pulls'),
            },
            {
              label: 'Analytics',
              active: tab === 'analytics',
              onClick: () => setTab('analytics'),
            },
          ]}
        />
      </div>

      {tab === 'requests' && <RequestsTab onOpenCount={setOpenRequests} />}

      {tab === 'pulls' && <PullsTab />}

      {tab === 'analytics' && <SourceAnalyticsTab />}

      {tab === 'sources' && requestsWaiting && (
        <Notice
          className="mb-4"
          actions={
            <Btn size="sm" onClick={() => setTab('requests')}>
              Review
            </Btn>
          }
        >
          {openRequests === '1'
            ? 'Someone asked for a board to be added.'
            : `${openRequests} requests for boards to be added are waiting.`}
        </Notice>
      )}

      {tab === 'sources' && <SourcesTab ledger={ledger} />}

      <SourceImportDrawer
        open={importing}
        onClose={() => setImporting(false)}
        onImported={() => void ledger.load()}
      />

      <SourceDrawer
        source={editing}
        armOffConfirm={editingArmedOff}
        lastPull={
          editing !== null && editing !== 'new'
            ? lastPullOf(editing)
            : undefined
        }
        busy={busy}
        hasIntervals={hasIntervals}
        onClose={() => {
          setEditingArmedOff(false)
          setEditing(null)
        }}
        onSave={saveFromDrawer}
        onPull={(name) => pull([name])}
        onToggleActive={toggleActive}
        deleteBlocked={deleteBlocked}
        onDelete={deleteSource}
        onDismissBlocked={() => setDeleteBlocked(null)}
      />
    </div>
  )
}
