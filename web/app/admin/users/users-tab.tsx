'use client'

import {
  ConnectionFooter,
  fetchListJson,
  Field,
  FieldGrid,
  Skeleton,
  SubLine,
  Tag,
  useConnection,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import type { AdminUser } from '@/app/admin/lib/api'
import { InvitesPanel } from './invites-panel'
import { KeyTag } from './user-detail'
import { BASE_PATH } from '@/lib/base-path'

/** The people with an account, most recently seen first. It lives with the
 *  page, not the tab, because the page header shows its count. */
export function useUserList() {
  return useConnection<AdminUser>({
    query: 'people',
    nodeKey: (u) => u.id,
    rememberAs: 'admin-people',
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ first: String(first) })
      if (after) qs.set('after', after)
      return fetchListJson(`${BASE_PATH}/admin/api/people?${qs}`, signal)
    },
  })
}

/**
 * Everyone with a tracker account, one card each. There are a handful of
 * people, so each card carries what a ledger row spread over eleven
 * columns did, readable at a glance: who they are, when they were last
 * here, how much of the catalog reaches them, and whose key they spend.
 * A card opens the person's full detail.
 */
export function UsersTab({
  list,
  onOpen,
}: {
  list: ReturnType<typeof useUserList>
  onOpen: (id: number) => void
}) {
  return (
    <div className="space-y-4">
      {/* Above the people, not after them: the list grows as it is
          scrolled, so anything below it cannot be reached. */}
      <InvitesPanel />
      <div className="grid items-start gap-4 lg:grid-cols-2 2xl:grid-cols-3">
        {list.status === 'loading' &&
          list.nodes.length === 0 &&
          Array.from({ length: CARD_SKELETONS }, (_, i) => (
            <Skeleton key={i} className="h-40 rounded-lg" />
          ))}
        {list.nodes.map((u) => (
          <PersonCard key={u.id} user={u} onOpen={() => onOpen(u.id)} />
        ))}
      </div>
      {/* All of a handful of people need no "All 4 people" strip under
          them; the footer speaks while it has something to say. */}
      {(list.status !== 'ready' ||
        list.hasNextPage ||
        list.loadingMore ||
        list.failure !== null ||
        list.nodes.length === 0) && (
        <ConnectionFooter
          list={list}
          noun="people"
          empty="No one has an account yet. Invite someone above."
          className="rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]"
        />
      )}
    </div>
  )
}

function PersonCard({
  user: u,
  onOpen,
}: {
  user: AdminUser
  onOpen: () => void
}) {
  const name = u.name || u.email || u.sub.slice(0, 12)
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`Open ${name}`}
      className="block w-full rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)] p-4 text-left hover:bg-[var(--x-wash)] focus-visible:bg-[var(--x-wash)]"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="min-w-0">
          <span className="block truncate text-[15px] text-[var(--x-ink)]">
            {name}
          </span>
          {u.name && u.email && <SubLine>{u.email}</SubLine>}
        </span>
        <span className="text-xs text-[var(--x-slate)] tabular-nums">
          {u.last_seen_at
            ? `seen ${fmtDateTime(u.last_seen_at)}`
            : 'never seen'}
        </span>
      </div>
      <FieldGrid cols={3} className="mt-3 grid-cols-2">
        <Field label="On their board" value={fmtInt(u.visible)} />
        <Field label="Picked by filters" value={fmtInt(u.working_set)} />
        <Field label="Acted on" value={fmtInt(u.acted_on)} />
        <Field label="Sources" value={fmtInt(u.sources)} />
        <Field label="Filters on" value={fmtInt(u.enabled_filters)} />
        <Field
          label="Shared-key tokens, week"
          value={fmtInt(u.owner_tokens_week)}
        />
      </FieldGrid>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {u.deleting_at && <Tag tone="danger">being deleted</Tag>}
        <KeyTag hasByo={u.has_byo_key} provider={u.ai_provider} />
        {u.groups.length > 0 && (
          <span className="min-w-0 truncate text-xs text-[var(--x-ash)]">
            {u.groups.join(', ')}
          </span>
        )}
      </div>
    </button>
  )
}

/** As many placeholders as a typical account count, so the grid does not
 *  jump when the cards land. */
const CARD_SKELETONS = 3
