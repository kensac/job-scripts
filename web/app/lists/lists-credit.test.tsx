// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ListsCredit } from './lists-credit'

vi.mock('next/navigation', () => ({ usePathname: () => '/lists' }))

describe('ListsCredit', () => {
  const dom = domTest()
  const link = () => document.querySelector('a')

  it('links the instance credit, quietly, without handing over the opener', async () => {
    await dom.render(
      <ListsCredit
        credit={{ text: 'Run by an example', url: 'https://example.com/' }}
      />,
    )
    expect(link()?.textContent).toBe('Run by an example')
    expect(link()?.getAttribute('href')).toBe('https://example.com/')
    expect(link()?.getAttribute('rel')).toBe('noopener')
  })

  it.each([null, undefined])(
    'renders nothing without a credit (%s)',
    async (credit) => {
      await dom.render(<ListsCredit credit={credit} />)
      expect(document.body.textContent).toBe('')
    },
  )

  it.each(['javascript:alert(1)', '/', 'data:text/html,x', ''])(
    'renders nothing for a url that is not http(s): %s',
    async (url) => {
      await dom.render(
        <ListsCredit credit={{ text: 'Run by an example', url }} />,
      )
      expect(link()).toBeNull()
    },
  )
})
