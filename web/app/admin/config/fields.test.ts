import { describe, expect, it } from 'vitest'
import { controlFor } from './fields'

describe('controlFor', () => {
  it('edits a json-kind key as JSON whatever its type', () => {
    const def = {
      type: 'ModelEquivalence',
      kind: 'json',
      help: '',
      choices: [],
    }
    expect(controlFor('verdict_model_equivalence', def, [])).toBe('json')
  })
})
