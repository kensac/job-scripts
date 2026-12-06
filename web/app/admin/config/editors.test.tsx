// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ExpandedEditor, InlineControl } from './fields'

const dom = domTest()

const HOSTS = { type: 'dict', kind: 'hosts', help: '', choices: [] }
const INT = { type: 'int', kind: 'value', help: '', choices: [] }

function type(label: string, value: string) {
  const input = document.querySelector<HTMLInputElement>(
    `input[aria-label="${label}"]`,
  )!
  const setter = Object.getOwnPropertyDescriptor(
    HTMLInputElement.prototype,
    'value',
  )!.set!
  setter.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
}
const field = (label: string) =>
  document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!

it('adds a host with its rate as a number, and keeps what was typed when refused', async () => {
  const onSave = vi.fn(async () => false)
  await dom.render(
    <ExpandedEditor
      k="fetch_host_limits"
      def={HOSTS}
      control="table"
      value={{ 'a.example': 4 }}
      busy={false}
      onSave={onSave}
    />,
  )
  await act(async () => {
    type('New key for Fetch host limits', 'B.example')
    type('Value for the new Fetch host limits key', '12')
  })
  await dom.click('Add')
  expect(onSave).toHaveBeenCalledWith({ 'a.example': 4, 'b.example': 12 })
  expect(field('New key for Fetch host limits').value).toBe('B.example')
  expect(field('Value for the new Fetch host limits key').value).toBe('12')
})

it('sends no host rate that is not a positive whole number', async () => {
  const onSave = vi.fn(async () => true)
  await dom.render(
    <ExpandedEditor
      k="fetch_host_limits"
      def={HOSTS}
      control="table"
      value={{ 'a.example': 4 }}
      busy={false}
      onSave={onSave}
    />,
  )
  await act(async () => {
    type('New key for Fetch host limits', 'b.example')
    type('Value for the new Fetch host limits key', '1.5')
  })
  await dom.click('Add')
  await act(async () => type('Value for a.example', '0'))
  await dom.click('Save values')
  expect(onSave).not.toHaveBeenCalled()
})

it('removes a row without saving a value typed into another', async () => {
  const onSave = vi.fn(async () => true)
  await dom.render(
    <ExpandedEditor
      k="fetch_host_limits"
      def={HOSTS}
      control="table"
      value={{ 'a.example': 4, 'b.example': 6 }}
      busy={false}
      onSave={onSave}
    />,
  )
  await act(async () => type('Value for b.example', '9'))
  await dom.click('Remove')
  await dom.click('Remove?')
  expect(onSave).toHaveBeenCalledWith({ 'b.example': 6 })
})

it('keeps a typed number when the write is refused, and sends none that is not whole', async () => {
  const onSave = vi.fn(async () => false)
  await dom.render(
    <InlineControl
      k="digest_hour"
      def={INT}
      control="number"
      value={7}
      busy={false}
      onSave={onSave}
    />,
  )
  await act(async () => type('Digest hour', '1.5'))
  await dom.click('Save')
  expect(onSave).not.toHaveBeenCalled()

  await act(async () => type('Digest hour', '9'))
  await dom.click('Save')
  expect(onSave).toHaveBeenCalledWith(9)
  expect(field('Digest hour').value).toBe('9')
})
