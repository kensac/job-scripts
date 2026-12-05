import { describe, expect, it } from 'vitest'

import { readChunkedReportPage } from './report-capture'

describe('chunked application report', () => {
  it('refuses missing chunk metadata', async () => {
    const readChunk = async () => ''
    await expect(readChunkedReportPage(0, readChunk)).rejects.toThrow(
      'Report chunks are unavailable',
    )
    await expect(readChunkedReportPage(NaN, readChunk)).rejects.toThrow(
      'Report chunks are unavailable',
    )
  })
  it('reads only on demand and restores Unicode across chunk boundaries', async () => {
    const page = {
      title: 'Apply',
      html: 'a'.repeat(500_000) + '🧭',
      fields: [{ key: 'name' }],
    }
    const bytes = new TextEncoder().encode(JSON.stringify(page))
    const boundary = bytes.indexOf(0xf0) + 2
    const parts = [bytes.subarray(0, boundary), bytes.subarray(boundary)]
    const requested: number[] = []
    const result = await readChunkedReportPage(parts.length, async (index) => {
      requested.push(index)
      let binary = ''
      for (let offset = 0; offset < parts[index].length; offset += 32_000) {
        binary += String.fromCharCode(
          ...parts[index].subarray(offset, offset + 32_000),
        )
      }
      return btoa(binary)
    })
    expect(requested).toEqual([0, 1])
    expect(result).toEqual(page)
  })
})
