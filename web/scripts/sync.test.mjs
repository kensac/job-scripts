import { describe, expect, it } from 'vitest'
import { transform, webPath } from './sync.mjs'

const IMPORT = "import { BASE_PATH } from '@/lib/base-path'"

describe('webPath', () => {
  it('moves each surface to its route here', () => {
    expect(webPath('app/(jobs)/job-tracker/(app)/inbox/page.tsx')).toBe(
      'app/(tracker)/(app)/inbox/page.tsx',
    )
    expect(webPath('app/(jobs)/job-scripts/ui/kit/shell.tsx')).toBe(
      'app/admin/ui/kit/shell.tsx',
    )
    expect(webPath('app/(jobs)/job-lists/page.tsx')).toBe('app/lists/page.tsx')
    expect(webPath('lib/jobs/tracker/views.ts')).toBe(
      'lib/jobs/tracker/views.ts',
    )
  })

  it('knows what this app replaced and what it never had', () => {
    expect(webPath('app/(jobs)/job-tracker/api/[...path]/route.ts')).toBeNull()
    expect(webPath('lib/jobs/lists/public-proxy.ts')).toBeNull()
    expect(webPath('app/(site)/blog/page.tsx')).toBeUndefined()
    expect(webPath('lib/datex.ts')).toBeUndefined()
  })
})

describe('transform', () => {
  it('moves imports with their files', () => {
    expect(
      transform("import { Btn } from '@/app/(jobs)/job-scripts/ui/kit'\n"),
    ).toBe("import { Btn } from '@/app/admin/ui/kit'\n")
  })

  it('moves page links without the base path, which Next adds', () => {
    expect(transform("href='/job-tracker/settings'")).toBe("href='/settings'")
    expect(transform('redirect("/job-tracker")')).toBe('redirect("/")')
    expect(transform('`/job-tracker?statuses=${s}`')).toBe('`/?statuses=${s}`')
    expect(transform("'/job-scripts/queue'")).toBe("'/admin/queue'")
    expect(transform("'/job-scripts'")).toBe("'/admin'")
    expect(transform('`${URL}/job-lists/${slug}`')).toBe(
      '`${URL}/lists/${slug}`',
    )
    expect(transform("'https://example.com/job-lists/tech'")).toBe(
      "'https://example.com/lists/tech'",
    )
  })

  it('leaves a path that only starts like a surface alone', () => {
    expect(transform("'/job-trackers'")).toBe("'/job-trackers'")
    expect(transform('// the /job-tracker prefix')).toBe(
      '// the /job-tracker prefix',
    )
  })

  it('points requests at this origin, under the base path', () => {
    const out = transform(
      "const a = 1\nfetch('/job-scripts/api/config', { cache: 'no-store' })\n",
    )
    expect(out).toContain('fetch(`${BASE_PATH}/admin/api/config`')
    expect(out).toContain(IMPORT)
    expect(transform('fetch(`/job-tracker/api${path}`)')).toContain(
      'fetch(`${BASE_PATH}/api/v1${path}`)',
    )
    expect(transform('fetch(`/api/job-lists/${slug}?${q}`)')).toContain(
      '`${BASE_PATH}/api/v1/public/job-lists/${slug}?${q}`',
    )
  })

  it('braces a request URL that was a JSX attribute string', () => {
    expect(transform('<a href="/job-tracker/api/user/x">')).toContain(
      '<a href={`${BASE_PATH}/api/v1/user/x`}>',
    )
  })

  it('does not take a comparison for a JSX attribute', () => {
    expect(
      transform("if (url === '/job-scripts/api/checks/run') x()"),
    ).toContain('if (url === `${BASE_PATH}/admin/api/checks/run`) x()')
  })

  it('gives absolute self-links and cookie paths the base path', () => {
    expect(
      transform('const u = `${window.location.origin}/job-lists/${s}`'),
    ).toContain('`${window.location.origin}${BASE_PATH}/lists/${s}`')
    expect(transform('`a=b; path=/job-lists; max-age=0`')).toContain(
      '`a=b; path=${BASE_PATH}/lists; max-age=0`',
    )
  })

  it('imports the base path only where code uses it', () => {
    expect(
      transform('/** served at `/api/job-lists/*` */\nconst a = 1\n'),
    ).not.toContain(IMPORT)
  })
})

describe('transform, paths after a lead', () => {
  it('moves a request after the page origin as a request, with the base path', () => {
    expect(
      transform('const u = `${window.location.origin}/job-tracker/api/user/x`'),
    ).toContain('`${window.location.origin}${BASE_PATH}/api/v1/user/x`')
  })

  it('moves a request after an absolute host as a request', () => {
    expect(transform("'http://localhost/job-scripts/api/jobs?first=1'")).toBe(
      "'http://localhost/admin/api/jobs?first=1'",
    )
  })

  it('makes a quoted cookie path a template, so the base path is read', () => {
    const out = transform("document.cookie = 'rail=1; path=/job-scripts'")
    expect(out).toContain('document.cookie = `rail=1; path=${BASE_PATH}/admin`')
    expect(out).toContain("import { BASE_PATH } from '@/lib/base-path'")
  })
})
