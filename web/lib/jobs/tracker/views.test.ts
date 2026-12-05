// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'

const getSettings = vi.fn(async () => ({
  prefs: { views: { board: [{ name: 'Old', params: { q: 'x' } }] } },
}))
vi.mock('./client', () => ({
  listViews: vi.fn(async () => []),
  createView: vi.fn(),
  updateView: vi.fn(),
  deleteView: vi.fn(),
  getSettings,
}))

describe('trackerViewStore', () => {
  it('leaves a page empty once every view is deleted, whatever prefs.views holds', async () => {
    const { trackerViewStore } = await import('./views')
    expect(await trackerViewStore.load('board')).toEqual([])
    expect(getSettings).not.toHaveBeenCalled()
  })
})
