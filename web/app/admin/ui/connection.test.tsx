// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { deferred, domTest } from '@/tests/dom'
import {
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  ListRequestError,
  Td,
  Tr,
  useConnection,
  type Connection,
} from './kit'

type Row = { id: number }

function page(ids: number[], next: string | null, total = 5): Connection<Row> {
  return {
    nodes: ids.map((id) => ({ id })),
    page_info: { end_cursor: next, has_next_page: next !== null },
    total_count: total,
  }
}

function List({
  fetchPage,
  query = 'a',
}: {
  fetchPage: (after: string | null) => Promise<Connection<Row>>
  query?: string
}) {
  const list = useConnection<Row>({
    query,
    fetchPage: (after) => fetchPage(after),
    nodeKey: (n) => n.id,
  })
  return (
    <div data-switching={list.switching}>
      <Ledger>
        <tbody>
          {list.nodes.map((n) => (
            <Tr key={n.id} data-row={n.id}>
              <Td>row {n.id}</Td>
            </Tr>
          ))}
          <ConnectionRows list={list} cells={['wide', 'num']} />
        </tbody>
      </Ledger>
      <ConnectionFooter list={list} noun="rows" empty="Nothing here." />
    </div>
  )
}

const rows = () =>
  Array.from(document.querySelectorAll('[data-row]')).map((r) =>
    Number(r.getAttribute('data-row')),
  )
const skeletons = () => document.querySelectorAll('tr[aria-hidden]').length

describe('useConnection with its footer', () => {
  const dom = domTest()

  it('reserves skeleton rows in the table while the first page loads', async () => {
    const first = deferred<Connection<Row>>()
    await dom.render(<List fetchPage={() => first.promise} />)
    expect(skeletons()).toBeGreaterThan(0)
    expect(document.querySelectorAll('tr[aria-hidden] td')).toHaveLength(
      skeletons() * 2,
    )
    await act(async () => first.resolve(page([1, 2], 'c2')))
    expect(rows()).toEqual([1, 2])
    expect(skeletons()).toBe(0)
    expect(dom.text()).toContain('2 of 5 rows')
  })

  it('appends later pages once, ends the list, and announces each page', async () => {
    const fetchPage = vi.fn(async (after: string | null) =>
      after === null ? page([1, 2], 'c2') : page([2, 3], null, 3),
    )
    await dom.render(<List fetchPage={fetchPage} />)
    await dom.click('Load more')
    expect(fetchPage).toHaveBeenLastCalledWith('c2')
    expect(rows()).toEqual([1, 2, 3])
    expect(dom.text()).toContain('All 3 rows')
    expect(document.querySelector('[aria-live]')?.textContent).toContain(
      'End of the list',
    )
    expect(dom.text()).not.toContain('Load more')
  })

  it('keeps loaded rows when a later page fails, and retries the same cursor', async () => {
    let fail = true
    const fetchPage = vi.fn(async (after: string | null) => {
      if (after === null) return page([1, 2], 'c2')
      if (fail) throw new ListRequestError('Upstream timed out.', 504)
      return page([3], null)
    })
    await dom.render(<List fetchPage={fetchPage} />)
    await dom.click('Load more')
    expect(rows()).toEqual([1, 2])
    expect(document.querySelector('[role=alert]')?.textContent).toContain(
      'Upstream timed out.',
    )
    fail = false
    await dom.click('Retry')
    expect(fetchPage).toHaveBeenLastCalledWith('c2')
    expect(rows()).toEqual([1, 2, 3])
  })

  it('says a failed first page failed, never that the list is empty', async () => {
    await dom.render(
      <List
        fetchPage={async () => {
          throw new ListRequestError('No database.', 503)
        }}
      />,
    )
    expect(dom.text()).toContain('Could not load rows. No database.')
    expect(dom.text()).not.toContain('Nothing here.')
  })

  it('reads a 404 as not deployed, with nothing to retry', async () => {
    await dom.render(
      <List
        fetchPage={async () => {
          throw new ListRequestError('Not Found', 404)
        }}
      />,
    )
    expect(dom.text()).toContain('not deployed yet')
    expect(dom.text()).not.toContain('Retry')
  })

  it('renders the empty sentence for an empty answer', async () => {
    await dom.render(<List fetchPage={async () => page([], null, 0)} />)
    expect(dom.text()).toContain('Nothing here.')
  })

  it('keeps the old rows on screen until a new query answers, and drops a superseded reply', async () => {
    const replies: Record<
      string,
      ReturnType<typeof deferred<Connection<Row>>>
    > = {}
    let current = 'a'
    const fetchPage = () => {
      replies[current] = deferred<Connection<Row>>()
      return replies[current].promise
    }
    await dom.render(<List fetchPage={fetchPage} />)
    await act(async () => replies.a.resolve(page([1], null, 1)))
    current = 'b'
    await dom.render(<List fetchPage={fetchPage} query="b" />)
    expect(rows()).toEqual([1])
    expect(skeletons()).toBe(0)
    expect(
      document
        .querySelector('[data-switching]')
        ?.getAttribute('data-switching'),
    ).toBe('true')
    current = 'c'
    await dom.render(<List fetchPage={fetchPage} query="c" />)
    await act(async () => replies.b.resolve(page([7], null, 1)))
    expect(rows()).toEqual([1])
    await act(async () => replies.c.resolve(page([9], null, 1)))
    expect(rows()).toEqual([9])
  })

  it('loads the next page when the footer nears the viewport', async () => {
    let fire: () => void = () => {}
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        constructor(cb: IntersectionObserverCallback) {
          fire = () =>
            cb(
              [{ isIntersecting: true } as IntersectionObserverEntry],
              this as unknown as IntersectionObserver,
            )
        }
        observe() {}
        disconnect() {}
      },
    )
    const fetchPage = vi.fn(async (after: string | null) =>
      after === null ? page([1], 'c2') : page([2], null, 2),
    )
    await dom.render(<List fetchPage={fetchPage} />)
    await act(async () => fire())
    expect(fetchPage).toHaveBeenLastCalledWith('c2')
    expect(rows()).toEqual([1, 2])
  })
})
