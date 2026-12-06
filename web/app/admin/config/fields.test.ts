import { describe, expect, it } from 'vitest'
import {
  controlFor,
  numberProblem,
  parseKey,
  splitHelp,
  wholerDuration,
  type ConfigKeyDef,
} from './fields'

const def = (over: Partial<ConfigKeyDef>): ConfigKeyDef => ({
  type: 'int',
  help: '',
  label: 'A setting',
  choices: [],
  tier: 'basic',
  ...over,
})

describe('controlFor', () => {
  it('edits a json-kind list as JSON whatever its type', () => {
    expect(controlFor(def({ type: 'list', kind: 'json', default: [] }))).toBe(
      'json',
    )
  })

  it('gives a flat json object one input per field', () => {
    expect(
      controlFor(
        def({
          type: 'dict',
          kind: 'json',
          default: { url: '', model: '', chunk_chars: 6000 },
        }),
      ),
    ).toBe('form')
  })

  it('picks the extension policy editor from the kind, not the key', () => {
    expect(controlFor(def({ type: 'dict', kind: 'policy' }))).toBe('policy')
  })

  it('offers a menu for numeric choices', () => {
    expect(controlFor(def({ type: 'int', choices: [15, 30, 60] }))).toBe('menu')
  })

  it('falls back to JSON for a structured value with no control of its own', () => {
    expect(controlFor(def({ type: 'list', kind: 'value' }))).toBe('json')
    expect(controlFor(def({ type: 'dict', kind: 'value' }))).toBe('json')
  })
})

describe('numberProblem', () => {
  const bounded = def({ type: 'int', minimum: 1, maximum: 23 })
  it('accepts a whole number inside the bounds', () => {
    expect(numberProblem('17', bounded)).toBeNull()
  })
  it('names the bound a number falls outside', () => {
    expect(numberProblem('0', bounded)).toEqual({ reason: 'min', bound: 1 })
    expect(numberProblem('24', bounded)).toEqual({ reason: 'max', bound: 23 })
  })
  it('refuses a fraction for a whole-number key and text for any', () => {
    expect(numberProblem('2.5', bounded)).toEqual({ reason: 'whole' })
    expect(numberProblem('soon', bounded)).toEqual({ reason: 'number' })
    expect(numberProblem('  ', bounded)).toEqual({ reason: 'number' })
  })
})

describe('wholerDuration', () => {
  it('says a duration in the largest unit it divides into', () => {
    expect(wholerDuration(168, 'hours')).toEqual({ count: 7, unit: 'days' })
    expect(wholerDuration(86400, 'seconds')).toEqual({
      count: 1,
      unit: 'days',
    })
    expect(wholerDuration(480, 'minutes')).toEqual({ count: 8, unit: 'hours' })
  })
  it('adds nothing when the stored unit is already the best one', () => {
    expect(wholerDuration(30, 'days')).toBeNull()
    expect(wholerDuration(25, 'hours')).toBeNull()
    expect(wholerDuration(20, 'usd')).toBeNull()
  })
})

describe('parseKey', () => {
  it('renders a key served without the newer metadata', () => {
    const parsed = parseKey('some_new_key', {
      type: 'int',
      help: 'Something.',
      choices: [],
    })
    expect(parsed).toMatchObject({
      label: 'Some new key',
      tier: 'basic',
      minimum: undefined,
      unit: undefined,
    })
  })
})

describe('parseKey numeric choices', () => {
  it('offers a number key its number_choices, as numbers', () => {
    const parsed = parseKey('ingest_interval_minutes', {
      type: 'int',
      help: '',
      choices: [],
      number_choices: [15, 30, 60],
    })
    expect(parsed?.choices).toEqual([15, 30, 60])
  })
})

describe('splitHelp', () => {
  it('keeps the first sentence and puts the rest behind the hint', () => {
    expect(splitHelp('One fact. The derivation, at length.')).toEqual([
      'One fact.',
      'The derivation, at length.',
    ])
    expect(splitHelp('Only one.')).toEqual(['Only one.', null])
  })
})
