import { describe, expect, it } from 'vitest'
import { canonical, keysOf, keysUsedIn } from './messages.mjs'

describe('messages', () => {
  it('lists nested keys dotted', () => {
    expect(keysOf({ A: { b: 'x', c: { d: 'y' } } })).toEqual(['A.b', 'A.c.d'])
  })

  it('writes every level in key order', () => {
    expect(canonical({ b: '1', a: { d: '2', c: '3' } })).toBe(
      '{\n  "a": {\n    "c": "3",\n    "d": "2"\n  },\n  "b": "1"\n}\n',
    )
  })

  it('joins a namespace to the keys its file names', () => {
    const used = keysUsedIn(
      "const t = useTranslations('SignIn')\nt('title'); t('error.wrong')",
    )
    expect(used.has('SignIn.title')).toBe(true)
    expect(used.has('SignIn.error.wrong')).toBe(true)
  })

  it('reads a server namespace given as an option', () => {
    const used = keysUsedIn(
      "const t = await getTranslations({ locale, namespace: 'Meta' })\nt('title')",
    )
    expect(used.has('Meta.title')).toBe(true)
  })

  it('uses nothing in a file that opens no translations', () => {
    expect(keysUsedIn("const title = 'title'").size).toBe(0)
  })
})
