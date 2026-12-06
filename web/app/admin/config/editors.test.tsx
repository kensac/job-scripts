// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ExpandedEditor, InlineControl, type ConfigKeyDef } from './fields'

const dom = domTest()

const HOSTS: ConfigKeyDef = {
  type: 'dict',
  kind: 'hosts',
  help: '',
  label: 'Page fetches per host',
  choices: [],
  tier: 'advanced',
}
const INT: ConfigKeyDef = {
  type: 'int',
  kind: 'value',
  help: '',
  label: 'Digest hour',
  choices: [],
  tier: 'basic',
}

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

const NEW_NAME = 'New name for Page fetches per host'
const NEW_VALUE = 'Value for the new Page fetches per host entry'

function props(def: ConfigKeyDef, onSave: (v: unknown) => Promise<boolean>) {
  return {
    id: 'field',
    label: def.label,
    def,
    busy: false,
    errorId: undefined,
    onSave,
    report: vi.fn(),
  }
}

it('adds a host with its rate as a number, and keeps what was typed when refused', async () => {
  const onSave = vi.fn(async () => false)
  await dom.render(
    <ExpandedEditor
      {...props(HOSTS, onSave)}
      control="table"
      value={{ 'a.example': 4 }}
    />,
  )
  await act(async () => {
    type(NEW_NAME, 'B.example')
    type(NEW_VALUE, '12')
  })
  await dom.click('Add')
  expect(onSave).toHaveBeenCalledWith({ 'a.example': 4, 'b.example': 12 })
  expect(field(NEW_NAME).value).toBe('B.example')
  expect(field(NEW_VALUE).value).toBe('12')
})

it('sends no host rate that is not a positive whole number, and says why', async () => {
  const onSave = vi.fn(async () => true)
  const p = props(HOSTS, onSave)
  await dom.render(
    <ExpandedEditor {...p} control="table" value={{ 'a.example': 4 }} />,
  )
  await act(async () => {
    type(NEW_NAME, 'b.example')
    type(NEW_VALUE, '1.5')
  })
  await dom.click('Add')
  await act(async () => type('Value for a.example', '0'))
  await dom.click('Save values')
  expect(onSave).not.toHaveBeenCalled()
  expect(p.report).toHaveBeenCalledWith(
    'a.example takes a whole number of at least 1.',
  )
})

it('removes a row without saving a value typed into another', async () => {
  const onSave = vi.fn(async () => true)
  await dom.render(
    <ExpandedEditor
      {...props(HOSTS, onSave)}
      control="table"
      value={{ 'a.example': 4, 'b.example': 6 }}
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
    <InlineControl {...props(INT, onSave)} control="number" value={7} />,
  )
  await act(async () => type('Digest hour', '1.5'))
  await dom.click('Save')
  expect(onSave).not.toHaveBeenCalled()

  await act(async () => type('Digest hour', '9'))
  await dom.click('Save')
  expect(onSave).toHaveBeenCalledWith(9)
  expect(field('Digest hour').value).toBe('9')
})
