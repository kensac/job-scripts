import eslintPluginPrettierRecommended from 'eslint-plugin-prettier/recommended'
import nextCoreWebVitals from 'eslint-config-next/core-web-vitals'
import nextTypescript from 'eslint-config-next/typescript'

// The same lint contract as the portfolio copy of these surfaces
// (SYNC.md), so a file mirrored from there passes here unchanged.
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
      // states). Warn, matching the portfolio copy.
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
