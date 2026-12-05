import { vi } from 'vitest'

// jsdom does not implement scrollIntoView, and the job kit's panels and
// menus call it whenever the active row changes. Stub it once for every
// jsdom test so a component test does not have to know that. Node-environment
// tests have no HTMLElement and skip this.
if (
  typeof HTMLElement !== 'undefined' &&
  !HTMLElement.prototype.scrollIntoView
) {
  HTMLElement.prototype.scrollIntoView = () => {}
}

// A component test renders without the root layout, so the provider that
// hands client components their messages is absent. Every test reads the
// English catalog directly instead; the words a test asserts on are the
// ones a person sees.
vi.mock('next-intl', async (importOriginal) => {
  const real = await importOriginal<typeof import('next-intl')>()
  const { default: messages } = await import('./messages/en.json')
  return {
    ...real,
    useTranslations: (namespace?: string) =>
      real.createTranslator({ locale: 'en', messages, namespace } as never),
  }
})
