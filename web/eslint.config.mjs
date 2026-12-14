import eslintPluginPrettierRecommended from 'eslint-plugin-prettier/recommended'
import nextCoreWebVitals from 'eslint-config-next/core-web-vitals'
import nextTypescript from 'eslint-config-next/typescript'

// eslint-config-next registers jsx-a11y with only a handful of its rules
// on; this turns on its recommended set from that same plugin instance.
const a11y = nextCoreWebVitals.find((c) => c.plugins?.['jsx-a11y']).plugins[
  'jsx-a11y'
]

// Code already held to the strings rule (react/jsx-no-literals) that the
// rest of web/ is converging on.
const OWN = [
  'app/layout.tsx',
  'app/(auth)/**',
  'app/api/**',
  'app/realtime/**',
  'lib/identity/**',
  'lib/telemetry/**',
  'app/(tracker)/(app)/preferences/account-panel.tsx',
  'app/(tracker)/(app)/preferences/imap-connection.tsx',
  'app/admin/config/**',
  'app/admin/model-prices/**',
  'app/admin/setup/**',
  'app/admin/sources/import-sources.tsx',
]

// Next's lint contract, plus accessibility, boundaries and strings. A
// finding in older code that predates a rule is recorded in
// eslint-suppressions.json, which may only shrink: eslint fails when a suppression no longer matches anything, so a
// fixed finding has to leave the file (`npx eslint . --prune-suppressions`).
const eslintConfig = [
  {
    ignores: [
      '.next/**',
      '.next-*/**',
      'out/**',
      'coverage/**',
      'next-env.d.ts',
      '**/*.md',
    ],
  },
  ...nextCoreWebVitals,
  ...nextTypescript,
  eslintPluginPrettierRecommended,
  {
    files: ['**/*.{ts,tsx}'],
    rules: a11y.flatConfigs.recommended.rules,
  },
  {
    // web/ is a client of the API and nothing else in the repository: it
    // never reaches into the extension (or any other tree) by path. What
    // the two share goes through a package under packages/, which in turn
    // imports neither.
    files: ['**/*.{ts,tsx,mjs}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              regex: '^(\\.\\./)+(extension|src|packages/[^/]+/src)(/|$)',
              message:
                'web/ does not import another tree of the repository by path; share it through a package.',
            },
            {
              regex: '^@/\\.\\./',
              message:
                'The @/ alias is web/ itself; it does not climb out of it.',
            },
          ],
        },
      ],
    },
  },
  {
    // New strings go in messages/en.json, read with next-intl, so the app
    // can be translated without hunting for them later. The older
    // surfaces move over in their own change.
    files: OWN.map((g) => `${g.endsWith('**') ? g + '/*.tsx' : g}`),
    rules: {
      'react/jsx-no-literals': ['error', { noStrings: false }],
    },
  },
  {
    // eslint-plugin-react-hooks 7 bundles the React Compiler rules. The
    // compiler is not adopted, and these flag working patterns.
    rules: {
      'react-hooks/set-state-in-effect': 'off',
      'react-hooks/refs': 'off',
      'react-hooks/immutability': 'off',
      'react-hooks/purity': 'off',
    },
  },
  {
    files: ['**/*.{ts,tsx}'],
    rules: {
      // EmptyText says "there is nothing"; LoadState says "we could not
      // find out". Rendering one for the other tells someone their list is
      // empty when the API is down (docs/agents/frontend.md, the four
      // states). A warning, not an error.
      'no-restricted-syntax': [
        'warn',
        {
          selector:
            "JSXElement[openingElement.name.name='EmptyText'] JSXText[value=/could not load|couldn't load|failed to load|could not be loaded|try a refresh|try again/i]",
          message:
            'EmptyText states an absence. A failed request is not an absence: use LoadState, which words both failures the same way everywhere.',
        },
        {
          selector:
            "JSXElement[openingElement.name.name='EmptyText'] Literal[value=/could not load|couldn't load|failed to load|could not be loaded|try a refresh|try again/i]",
          message:
            'EmptyText states an absence. A failed request is not an absence: use LoadState, which words both failures the same way everywhere.',
        },
      ],
    },
  },
]

export default eslintConfig
