import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { lintConfig } from './lint.config.ts'

type Diagnostic = { code?: string; filename: string; labels: { span: { line: number } }[] }
const nativeRules = new Set([
  'typescript/no-deprecated',
  'no-restricted-globals',
  'no-restricted-properties',
  'no-restricted-imports',
])

function fixture() {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  // Match `vp lint`, which runs type-aware rules through the bundled tsrs-lint backend.
  const tsrsLint = join(dirname(viteRequire.resolve('tsrs/package.json')), 'bin', 'tsrs-lint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-native-http-'))
  writeFileSync(
    join(directory, 'tsconfig.json'),
    JSON.stringify({
      compilerOptions: { target: 'ESNext', module: 'ESNext', lib: ['ESNext', 'DOM'], strict: true },
      include: ['web/**/*.ts', 'web/**/*.tsx'],
    }),
  )
  mkdirSync(join(directory, 'web/service'), { recursive: true })
  writeFileSync(
    join(directory, 'web/service/legacy.ts'),
    '/** @deprecated Use generated clients. */\nexport const get = (url: string) => Promise.resolve(url)\n',
  )
  const select = (rules: Record<string, unknown>) =>
    Object.fromEntries(Object.entries(rules).filter(([name]) => nativeRules.has(name)))
  writeFileSync(
    join(directory, '.oxlintrc.json'),
    JSON.stringify({
      categories: { correctness: 'off' },
      options: { typeAware: true },
      rules: select(lintConfig.rules),
      overrides: lintConfig.overrides.map((override) => ({
        ...override,
        rules: select(override.rules),
      })),
    }),
  )
  return {
    close: () => rmSync(directory, { recursive: true, force: true }),
    lint(source: string, file = 'web/feature.ts', flags: string[] = []) {
      mkdirSync(dirname(join(directory, file)), { recursive: true })
      writeFileSync(join(directory, file), source)
      const result = spawnSync(
        process.execPath,
        [oxlintBin, '--config', '.oxlintrc.json', '--format', 'json', ...flags, file],
        {
          cwd: directory,
          encoding: 'utf8',
          env: { ...process.env, OXLINT_TSGOLINT_PATH: tsrsLint },
        },
      )
      expect(result.error).toBeUndefined()
      expect([0, 1], result.stderr + result.stdout).toContain(result.status)
      return {
        status: result.status,
        diagnostics: JSON.parse(result.stdout).diagnostics as Diagnostic[],
      }
    },
  }
}

it('rejects each direct deprecated helper call and allows generated clients and local functions', () => {
  const test = fixture()
  try {
    const result = test.lint(
      [
        "import { get as read } from './service/legacy'",
        "import * as legacy from './service/legacy'",
        "read('/one')",
        "legacy.get('/two')",
        'const consoleClient = { get: (url: string) => Promise.resolve(url) }',
        "consoleClient.get('/allowed')",
        'const fetch = (url: string) => url',
        "fetch('/local')",
      ].join('\n'),
    )
    expect(result.diagnostics.map((d) => [d.code, d.labels[0]!.span.line])).toEqual([
      ['typescript(no-deprecated)', 3],
      ['typescript(no-deprecated)', 4],
    ])
  } finally {
    test.close()
  }
})

it('blocks native requests and client imports without blocking type-only imports', () => {
  const test = fixture()
  try {
    const result = test.lint(
      [
        "import ky from 'ky'",
        "import type { Options } from 'ky'",
        "fetch('/one')",
        "window.fetch('/two')",
        "globalThis['fetch']('/three')",
        'new XMLHttpRequest()',
        'new self.XMLHttpRequest()',
        "import { request } from 'node:https'",
      ].join('\n'),
    )
    expect(
      result.diagnostics
        .map((d) => [d.code ?? '', d.labels[0]!.span.line] as const)
        .sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0])),
    ).toEqual([
      ['eslint(no-restricted-imports)', 1],
      ['eslint(no-restricted-globals)', 3],
      ['eslint(no-restricted-properties)', 4],
      ['eslint(no-restricted-properties)', 5],
      ['eslint(no-restricted-globals)', 6],
      ['eslint(no-restricted-globals)', 7],
      ['eslint(no-restricted-properties)', 7],
      ['eslint(no-restricted-imports)', 8],
    ])
  } finally {
    test.close()
  }
})

it('rejects crypto.randomUUID in production Web code but allows it in tests', () => {
  const test = fixture()
  try {
    const source = [
      'crypto.randomUUID()',
      'globalThis.crypto.randomUUID()',
      'window.crypto?.randomUUID?.()',
      "typeof crypto.randomUUID === 'function'",
    ].join('\n')
    for (const file of ['web/feature.ts', 'web/feature.tsx']) {
      expect(test.lint(source, file).diagnostics.map((d) => d.labels[0]!.span.line)).toEqual([
        1, 2, 3, 4,
      ])
    }
    expect(test.lint(source, 'web/feature.spec.ts').diagnostics).toEqual([])
  } finally {
    test.close()
  }
})

it('preserves default global and property restrictions alongside storage and transport rules in web production TS files', () => {
  const test = fixture()
  try {
    const source = [
      'void global',
      'void self',
      'void ({} as { __proto__?: unknown }).__proto__',
      "localStorage.getItem('key')",
      "sessionStorage.getItem('key')",
      "fetch('/one')",
      'crypto.randomUUID()',
    ].join('\n')
    for (const file of ['web/feature.ts', 'web/feature.tsx']) {
      expect(
        test
          .lint(source, file)
          .diagnostics.map((d) => [d.code, d.labels[0]!.span.line] as const)
          .sort((a, b) => a[1] - b[1]),
      ).toEqual([
        ['eslint(no-restricted-globals)', 1],
        ['eslint(no-restricted-globals)', 2],
        ['eslint(no-restricted-properties)', 3],
        ['eslint(no-restricted-globals)', 4],
        ['eslint(no-restricted-globals)', 5],
        ['eslint(no-restricted-globals)', 6],
        ['eslint(no-restricted-properties)', 7],
      ])
    }
  } finally {
    test.close()
  }
})

it('preserves storage and service import restrictions alongside transport restrictions', () => {
  const test = fixture()
  try {
    const result = test.lint(
      "import { get } from './base'\nimport { useTheme } from 'next-themes'\nlocalStorage.getItem('key')\nwindow.localStorage.getItem('key')\nsessionStorage.getItem('key')\nwindow.sessionStorage.getItem('key')\nglobalThis.sessionStorage.getItem('key')\nfetch('/one')",
      'web/service/feature.ts',
    )
    expect(result.diagnostics.map((d) => d.labels[0]!.span.line).sort((a, b) => a - b)).toEqual([
      1, 2, 3, 4, 5, 6, 7, 8,
    ])
    expect(test.lint("fetch('/one')", 'web/instrumentation-client.ts').diagnostics).toHaveLength(1)
  } finally {
    test.close()
  }
})

it('rejects imports of retired service modules without blocking similarly named modules', () => {
  const test = fixture()
  try {
    const result = test.lint(
      [
        "import { fetchDatasets } from '@/service/datasets'",
        "import { fetchTools } from '@/service/tools'",
        "import { fetchPlugins } from '@/service/plugins'",
        "import { fetchIcons } from '@/service/plugins/icons'",
        "import { legacy } from '../../service/datasets'",
        "import type { Tool } from '@/service/tools'",
        "import { usePlugins } from '@/service/use-plugins'",
        "import { datasetPolicies } from '@/service/console/policies/datasets'",
        "import { consoleQuery } from '@/service/console'",
      ].join('\n'),
      'web/app/components/feature.ts',
    )
    const lines = result.diagnostics.map((d) => d.labels[0]!.span.line)
    expect(lines.sort((a, b) => a - b)).toEqual([1, 2, 3, 4, 5, 6])
    // Sibling policy modules inside web/service keep their relative imports.
    const policy = "import { workspacePluginPolicies } from './plugins'"
    expect(test.lint(policy, 'web/service/console/policies/workspace.ts').diagnostics).toEqual([])
  } finally {
    test.close()
  }
})

it('directs foxact storage imports to the Web storage module without blocking other foxact hooks', () => {
  const test = fixture()
  try {
    for (const file of ['web/app/components/feature.ts', 'web/service/feature.ts']) {
      const result = test.lint(
        [
          "import { createLocalStorageState } from 'foxact/create-local-storage-state'",
          "import { createSessionStorageState } from 'foxact/create-session-storage-state'",
          "import { useLocalStorage } from 'foxact/use-local-storage'",
          "import { useSessionStorage } from 'foxact/use-session-storage'",
          "import { useDebouncedValue } from 'foxact/use-debounced-value'",
        ].join('\n'),
        file,
      )
      expect(result.diagnostics.map((d) => d.labels[0]!.span.line).sort((a, b) => a - b)).toEqual([
        1, 2, 3, 4,
      ])
    }
  } finally {
    test.close()
  }
})

it('directs jotai storage imports to the Web storage module without blocking other jotai utils', () => {
  const test = fixture()
  try {
    for (const file of ['web/app/components/feature.ts', 'web/service/feature.ts']) {
      const result = test.lint(
        [
          "import { atomWithStorage } from 'jotai/utils'",
          "import { createJSONStorage, unstable_withStorageValidator } from 'jotai/utils'",
          "import { atomWithStorage as vanillaAtomWithStorage } from 'jotai/vanilla/utils'",
          "import { createJSONStorage as vanillaCreateJSONStorage } from 'jotai/vanilla/utils'",
          "import { atomWithLazy, selectAtom, useHydrateAtoms } from 'jotai/utils'",
          "import { atomWithLazy as vanillaAtomWithLazy } from 'jotai/vanilla/utils'",
        ].join('\n'),
        file,
      )
      expect(result.diagnostics.map((d) => d.labels[0]!.span.line).sort((a, b) => a - b)).toEqual([
        1, 2, 2, 3, 4,
      ])
    }
  } finally {
    test.close()
  }
})

it('disallows next-themes in web/features/theme while scoping rawHttpImports away from theme tests', () => {
  const test = fixture()
  try {
    expect(
      test
        .lint(
          "import { useTheme } from 'next-themes'\nimport ky from 'ky'\nvoid useTheme\nvoid ky",
          'web/features/theme/provider.tsx',
        )
        .diagnostics.map((d) => [d.code, d.labels[0]!.span.line]),
    ).toEqual([
      ['eslint(no-restricted-imports)', 1],
      ['eslint(no-restricted-imports)', 2],
    ])

    for (const file of [
      'web/features/theme/theme.spec.tsx',
      'web/features/theme/__tests__/theme.spec.tsx',
    ]) {
      expect(
        test
          .lint("import { useTheme } from 'next-themes'\nimport ky from 'ky'", file)
          .diagnostics.map((d) => [d.code, d.labels[0]!.span.line]),
      ).toEqual([['eslint(no-restricted-imports)', 1]])
    }
  } finally {
    test.close()
  }
})

it('checks deprecations in all Web scopes while allowing test and script transports', () => {
  const test = fixture()
  try {
    for (const file of [
      'web/feature.spec.ts',
      'web/feature.test.tsx',
      'web/__tests__/http.ts',
      'web/__mocks__/http.ts',
      'web/scripts/check.ts',
      'web/test/helper.ts',
      'web/vitest.setup.ts',
      'web/vitest.browser.setup.ts',
    ]) {
      const source = [
        "import ky from 'ky'",
        "fetch('/allowed')",
        '/** @deprecated Use the replacement. */',
        'function legacy() {}',
        'legacy()',
      ].join('\n')
      expect(
        test.lint(source, file).diagnostics.map((d) => [d.code, d.labels[0]!.span.line]),
      ).toEqual([['typescript(no-deprecated)', 5]])
    }
  } finally {
    test.close()
  }
})

it('rejects additional direct calls beyond the existing suppression count', () => {
  const test = fixture()
  try {
    const source = "import { get } from './service/legacy'\nget('/existing')\nfetch('/existing')"
    expect(test.lint(source, undefined, ['--suppress-all']).status).toBe(0)
    expect(test.lint(`${source}\nget('/new')\nfetch('/new')`).status).toBe(1)
  } finally {
    test.close()
  }
})

it('documents the accepted Oxlint gap for calls through an already baselined alias', () => {
  const test = fixture()
  try {
    const source = "import { get } from './service/legacy'\nconst saved = get\nsaved('/existing')"
    expect(test.lint(source).diagnostics.map((d) => d.labels[0]!.span.line)).toEqual([2])
    expect(test.lint(source, undefined, ['--suppress-all']).status).toBe(0)
    // Change this expectation and the documentation when Oxlint gains signature propagation.
    expect(test.lint(`${source}\nsaved('/new')`).diagnostics).toEqual([])
  } finally {
    test.close()
  }
})
