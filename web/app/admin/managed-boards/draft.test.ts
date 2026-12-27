import { expect, it } from 'vitest'
import type { ManagedBoard } from '@/app/admin/lib/api'
import { diffPatch, draftFrom } from './draft'

const board = {
  slug: 'internships',
  name: 'Internships',
  description: '',
  prompt: 'keep internships',
  requested_model: 'model',
  execution_mode: 'reuse',
  on_ambiguous: 'filter',
  fail_closed: true,
  bypass_sponsorship_filter: false,
  criteria: {
    date_posted_after: null,
    max_age_days: 30,
    excluded_locations: [],
    included_locations: [],
    included_terms: ['intern'],
  },
  sources: ['source-a'],
} as unknown as ManagedBoard

it('keeps a criterion the form has no field for when another one changes', () => {
  const draft = { ...draftFrom(board), maxAgeDays: '60' }
  expect(diffPatch(board, draft)).toEqual({
    criteria: {
      date_posted_after: null,
      max_age_days: 60,
      excluded_locations: [],
      included_locations: [],
      included_terms: ['intern'],
    },
  })
})

it('sends nothing for an untouched draft', () => {
  expect(diffPatch(board, draftFrom(board))).toEqual({})
})
