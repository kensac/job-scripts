// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import { MailBody } from './html-mail-body'

const dom = domTest()
const NOTE = 'This message was truncated when it was imported'

it('says a text of exactly the old import cut was truncated', async () => {
  await dom.render(<MailBody html={null} text={'a'.repeat(20_000)} />)
  expect(dom.text()).toContain(NOTE)
})

it('does not call a longer text truncated: bodies are stored whole now', async () => {
  await dom.render(<MailBody html={null} text={'a'.repeat(20_001)} />)
  expect(dom.text()).not.toContain(NOTE)
})
