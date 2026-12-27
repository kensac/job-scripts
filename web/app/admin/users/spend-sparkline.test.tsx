// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import { SpendSparkline } from './spend-sparkline'

const dom = domTest()

it('draws a day on the scale its gridlines are labelled with', async () => {
  const day = new Date().toISOString().slice(0, 10)
  // 1,000 tokens is its own axis maximum, so the bar ends on that line.
  await dom.render(
    <SpendSparkline
      rows={[{ day, key_source: 'owner', tokens: 1000, calls: 1 }]}
    />,
  )
  const chart = document.querySelector('svg')?.getAttribute('viewBox')
  const top = document.querySelector('line')?.getAttribute('y1')
  const bars = Array.from(document.querySelectorAll('rect[width="6"]'))
  const tallest = Math.max(...bars.map((r) => Number(r.getAttribute('height'))))
  expect(top).toBe('0')
  expect(tallest).toBe(Number(chart?.split(' ')[3]))
})
