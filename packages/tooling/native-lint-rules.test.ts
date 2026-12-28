import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it, vi } from 'vite-plus/test'
import { lintConfig } from './lint.config.ts'

// Each case starts several real Oxlint processes, which can exceed the default 5s on CI.
vi.setConfig({ testTimeout: 15_000 })

type Diagnostic = {
  code?: string
  help?: string
  labels: { span: { line: number } }[]
}

const targetRules = new Set([
  'no-restricted-imports',
  'node-js/no-restricted-require',
  'node/no-top-level-await',
  'unicorn/import-style',
])

const selectTargetRules = (rules: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(rules).filter(([name]) => targetRules.has(name)))

function fixture() {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-native-lint-rules-'))
  writeFileSync(
    join(directory, '.oxlintrc.json'),
    JSON.stringify({
      categories: { correctness: 'off' },
      env: lintConfig.env,
      plugins: ['node', 'unicorn'],
      jsPlugins: lintConfig.jsPlugins.filter(
        (plugin) => typeof plugin === 'object' && plugin.name === 'node-js',
      ),
      rules: selectTargetRules(lintConfig.rules),
      overrides: lintConfig.overrides
        .map((override) => ({
          ...override,
          rules: selectTargetRules(override.rules),
        }))
        .filter((override) => Object.keys(override.rules).length > 0),
    }),
  )

  return {
    close: () => rmSync(directory, { recursive: true, force: true }),
    lint(source: string, file: string) {
      const target = join(directory, file)
      mkdirSync(dirname(target), { recursive: true })
      writeFileSync(target, source)
      const result = spawnSync(
        process.execPath,
        [oxlintBin, '--config', '.oxlintrc.json', '--format', 'json', file],
        { cwd: directory, encoding: 'utf8' },
      )
      expect(result.error).toBeUndefined()
      expect([0, 1], result.stderr + result.stdout).toContain(result.status)
      return JSON.parse(result.stdout).diagnostics as Diagnostic[]
    },
  }
}

it('blocks local dist and node_modules path imports while allowing package imports containing dist', () => {
  const test = fixture()
  try {
    const blocked = test.lint(
      [
        "import a1 from 'dist'",
        "import a2 from 'dist/index.js'",
        "import a3 from './dist'",
        "import a4 from './dist/foo'",
        "import a5 from '../dist'",
        "import a6 from '../dist/foo'",
        "import a7 from '../../dist/foo/bar'",
        "import a8 from './sub/dist'",
        "import a9 from './sub/dist/bar'",
        "import a10 from '../sub/dist/bar'",
        "const a11 = import('../dist/foo')",
        "export { x } from '../dist/x'",
        "import b1 from 'node_modules'",
        "import b2 from 'node_modules/foo'",
        "import b3 from './node_modules'",
        "import b4 from './node_modules/foo'",
        "import b5 from '../node_modules'",
        "import b6 from '../node_modules/foo'",
        "import b7 from '../../node_modules/foo/bar'",
        "import b8 from '/abs/path/node_modules/foo'",
      ].join('\n'),
      'packages/example/src/index.ts',
    )
    expect(
      blocked.map((d) => [d.code, d.labels[0]!.span.line] as const).sort((a, b) => a[1] - b[1]),
    ).toEqual(
      Array.from({ length: 20 }, (_, index) => ['eslint(no-restricted-imports)', index + 1]),
    )

    const allowed = test.lint(
      [
        "import React from 'react'",
        "import 'reactflow/dist/style.css'",
        "import 'katex/dist/katex.min.css'",
        "import { RouterContext } from 'next/dist/shared/lib/router-context.shared-runtime'",
        "import Ajv2020 from 'ajv/dist/2020'",
        "import pdfjs from 'pdfjs-dist'",
        "import 'pdfjs-dist/build/pdf'",
        "import distance from 'distance'",
        "import helper from '@scope/dist-helper'",
        "import pkgSubpath from '@scope/pkg/dist/foo'",
        "import distributed from './distributed/foo'",
        "import distUtils from '../dist-utils/foo'",
        "import localVendor from './my-node_modules/foo'",
        'void React; void RouterContext; void Ajv2020; void pdfjs; void distance; void helper; void pkgSubpath; void distributed; void distUtils; void localVendor',
      ].join('\n'),
      'packages/example/src/allowed.ts',
    )
    expect(allowed).toEqual([])
  } finally {
    test.close()
  }
})

it('preserves dist and node_modules import restrictions across web, service, theme, and cli overrides while allowing scoped exceptions', () => {
  const test = fixture()
  try {
    const restrictedPaths = [
      'web/feature.ts',
      'web/service/client.ts',
      'web/features/theme/provider.ts',
      'cli/src/command.ts',
    ]
    const source =
      "import d from './dist/entry'\nimport n from '../node_modules/pkg'\nvoid d; void n"
    for (const file of restrictedPaths) {
      const diagnostics = test.lint(source, file)
      expect(
        diagnostics
          .filter((d) => d.help?.includes('Do not import'))
          .map((d) => [d.code, d.labels[0]!.span.line, d.help] as const)
          .sort((a, b) => a[1] - b[1]),
      ).toEqual([
        [
          'eslint(no-restricted-imports)',
          1,
          'Do not import local `dist` build artifacts directly.',
        ],
        ['eslint(no-restricted-imports)', 2, 'Do not import modules from `node_modules` by path.'],
      ])
    }

    expect(test.lint(source, 'packages/dev-proxy/bin/dev-proxy.js')).toEqual([])
  } finally {
    test.close()
  }
})

it('blocks CommonJS require paths into node_modules and local dist in .cjs files while allowing normal packages and bin entrypoints', () => {
  const test = fixture()
  try {
    const blocked = test.lint(
      [
        "const a = require('node_modules/foo')",
        "const b = require('./node_modules/foo')",
        "const c = require('../node_modules/foo')",
        "const d = require('../../node_modules/foo/bar')",
        "const e = require('/abs/path/node_modules/foo')",
        "const f = require('./dist/index.cjs')",
        "const g = require('../dist/helper')",
        'void a; void b; void c; void d; void e; void f; void g',
      ].join('\n'),
      'packages/example/src/extension.cjs',
    )
    expect(
      blocked.map((d) => [d.code, d.labels[0]!.span.line] as const).sort((a, b) => a[1] - b[1]),
    ).toEqual(
      Array.from({ length: 7 }, (_, index) => ['node-js(no-restricted-require)', index + 1]),
    )

    const allowed = test.lint(
      [
        "const fs = require('node:fs')",
        "const pdfjs = require('pdfjs-dist')",
        "const ajv = require('ajv/dist/2020')",
        "const helper = require('../dist-utils/foo')",
        'void fs; void pdfjs; void ajv; void helper',
      ].join('\n'),
      'packages/example/src/allowed.cjs',
    )
    expect(allowed).toEqual([])

    expect(
      test.lint(
        "const entry = require('../dist/cli.cjs')\nvoid entry",
        'packages/dev-proxy/bin/dev-proxy.cjs',
      ),
    ).toEqual([])
  } finally {
    test.close()
  }
})

it('enforces native node/no-top-level-await with scoped exemptions for tests, scripts, configs, nested cli, and bin', () => {
  const test = fixture()
  try {
    const topLevelAwait = 'await Promise.resolve(1)\n'
    for (const file of ['web/feature.ts', 'packages/example/src/index.ts', 'cli/src/main.ts']) {
      expect(test.lint(topLevelAwait, file).map((d) => [d.code, d.labels[0]!.span.line])).toEqual([
        ['node(no-top-level-await)', 1],
      ])
    }

    expect(
      test.lint('export async function run() { return await Promise.resolve(1) }\n', 'web/ok.ts'),
    ).toEqual([])

    for (const file of [
      'web/feature.spec.ts',
      'web/scripts/check.ts',
      'web/vitest.config.ts',
      'packages/example/cli/index.ts',
      'packages/dev-proxy/bin/dev-proxy.js',
    ]) {
      expect(test.lint(topLevelAwait, file)).toEqual([])
    }
  } finally {
    test.close()
  }
})

it('enforces named React imports in web/ while keeping namespace imports in dify-ui', () => {
  const test = fixture()
  try {
    const namedImports = [
      "import { useState } from 'react'",
      "import { createPortal } from 'react-dom'",
      "import { createRoot } from 'react-dom/client'",
      "import { renderToString } from 'react-dom/server'",
      'void useState; void createPortal; void createRoot; void renderToString',
    ].join('\n')
    const namespaceImports = [
      "import * as React from 'react'",
      "import * as ReactDOM from 'react-dom'",
      "import * as ReactDOMClient from 'react-dom/client'",
      "import * as ReactDOMServer from 'react-dom/server'",
      'void React; void ReactDOM; void ReactDOMClient; void ReactDOMServer',
    ].join('\n')
    const defaultImport = "import React from 'react'\nvoid React\n"

    expect(test.lint(namedImports, 'web/components/example.tsx')).toEqual([])
    expect(
      test
        .lint(namespaceImports, 'web/components/example.tsx')
        .filter((d) => d.code === 'unicorn(import-style)')
        .map((d) => [d.code, d.labels[0]!.span.line] as const)
        .sort((a, b) => a[1] - b[1]),
    ).toEqual([
      ['unicorn(import-style)', 1],
      ['unicorn(import-style)', 2],
      ['unicorn(import-style)', 3],
      ['unicorn(import-style)', 4],
    ])
    expect(
      test
        .lint(defaultImport, 'web/components/example.tsx')
        .map((d) => [d.code, d.labels[0]!.span.line] as const),
    ).toEqual([['unicorn(import-style)', 1]])

    expect(test.lint(namespaceImports, 'packages/dify-ui/src/example.tsx')).toEqual([])
    expect(
      test
        .lint(namedImports, 'packages/dify-ui/src/example.tsx')
        .map((d) => [d.code, d.labels[0]!.span.line] as const)
        .sort((a, b) => a[1] - b[1]),
    ).toEqual([
      ['unicorn(import-style)', 1],
      ['unicorn(import-style)', 2],
      ['unicorn(import-style)', 3],
      ['unicorn(import-style)', 4],
    ])
  } finally {
    test.close()
  }
})

it('blocks React FC and FunctionComponent imports in web/ production and test files while allowing other React type imports', () => {
  const test = fixture()
  try {
    const blockedSource = [
      "import type { FC } from 'react'",
      "import type { FunctionComponent } from 'react'",
      "import type { VFC, SFC } from 'react'",
      'export type A = FC',
      'export type B = FunctionComponent',
      'export type C = VFC',
      'export type D = SFC',
    ].join('\n')

    const allowedSource = [
      "import type { ComponentProps, ReactNode } from 'react'",
      'export type Props = ComponentProps<"div"> & { children?: ReactNode }',
    ].join('\n')

    const expectedMessage =
      'Do not use React.FC or FunctionComponent. Type component props directly on the parameter.'

    for (const file of [
      'web/components/example.tsx',
      'web/service/client.ts',
      'web/features/theme/provider.tsx',
      'web/components/example.spec.tsx',
      'web/components/__tests__/example.test.tsx',
    ]) {
      const blocked = test.lint(blockedSource, file)
      expect(
        blocked
          .map((d) => [d.code, d.labels[0]!.span.line, d.help] as const)
          .sort((a, b) => a[1] - b[1]),
      ).toEqual([
        ['eslint(no-restricted-imports)', 1, expectedMessage],
        ['eslint(no-restricted-imports)', 2, expectedMessage],
        ['eslint(no-restricted-imports)', 3, expectedMessage],
        ['eslint(no-restricted-imports)', 3, expectedMessage],
      ])

      expect(test.lint(allowedSource, file)).toEqual([])
    }
  } finally {
    test.close()
  }
})

it('restricts @langgenius/dify-ui/drawer imports in web/ while allowing sheet and dify-ui packages', () => {
  const test = fixture()
  try {
    const drawerSource = [
      "import type { DrawerProps } from '@langgenius/dify-ui/drawer'",
      "import { Drawer } from '@langgenius/dify-ui/drawer'",
      'export type Props = DrawerProps',
      'export const Component = Drawer',
    ].join('\n')

    const sheetSource = [
      "import type { SheetProps } from '@langgenius/dify-ui/sheet'",
      "import { Sheet } from '@langgenius/dify-ui/sheet'",
      'export type Props = SheetProps',
      'export const Component = Sheet',
    ].join('\n')

    const expectedMessage =
      'Use @langgenius/dify-ui/sheet for side panels. Reserve @langgenius/dify-ui/drawer for gesture-driven bottom sheets or mobile drawers, and add an inline suppression with a reason when gestures are required.'

    for (const file of [
      'web/components/example.tsx',
      'web/service/client.ts',
      'web/features/theme/provider.tsx',
      'web/components/example.spec.tsx',
      'web/components/__tests__/example.test.tsx',
    ]) {
      const blocked = test.lint(drawerSource, file)
      expect(
        blocked
          .map((d) => [d.code, d.labels[0]!.span.line, d.help] as const)
          .sort((a, b) => a[1] - b[1]),
      ).toEqual([
        ['eslint(no-restricted-imports)', 1, expectedMessage],
        ['eslint(no-restricted-imports)', 2, expectedMessage],
      ])

      expect(test.lint(sheetSource, file)).toEqual([])
    }

    for (const file of [
      'packages/dify-ui/src/drawer/index.spec.tsx',
      'packages/dify-ui-docs/src/examples/drawer.tsx',
    ]) {
      expect(test.lint(drawerSource, file)).toEqual([])
    }
  } finally {
    test.close()
  }
})

it('blocks es-toolkit and es-toolkit/compat root barrel imports in web/ while allowing subpath imports', () => {
  const test = fixture()
  try {
    const blockedSource = [
      "import { noop } from 'es-toolkit'",
      "import { debounce } from 'es-toolkit/compat'",
      "import type { DebouncedFunc } from 'es-toolkit/compat'",
      'export type Fn = DebouncedFunc<typeof noop>',
      'export const run = debounce(noop, 100)',
    ].join('\n')

    const allowedSource = [
      "import { uniqBy } from 'es-toolkit/array'",
      "import { noop } from 'es-toolkit/function'",
      "import { cloneDeep } from 'es-toolkit/object'",
      "import { isEqual } from 'es-toolkit/predicate'",
      "import debounce from 'es-toolkit/compat/debounce'",
      "import get from 'es-toolkit/compat/get'",
      'export const helpers = { uniqBy, noop, cloneDeep, isEqual, debounce, get }',
    ].join('\n')

    const expectedRootMessage =
      'Import from an es-toolkit category subpath (for example, `es-toolkit/array`, `es-toolkit/function`, `es-toolkit/object`, `es-toolkit/predicate`, `es-toolkit/string`) instead of the `es-toolkit` root barrel.'
    const expectedCompatMessage =
      'Import individual functions from `es-toolkit/compat/<fn>` (for example, `es-toolkit/compat/debounce` or `es-toolkit/compat/get`) instead of the `es-toolkit/compat` root barrel.'

    for (const file of [
      'web/components/example.tsx',
      'web/service/client.ts',
      'web/features/theme/provider.tsx',
      'web/components/example.spec.tsx',
      'web/components/__tests__/example.test.tsx',
    ]) {
      const blocked = test.lint(blockedSource, file)
      expect(
        blocked
          .map((d) => [d.code, d.labels[0]!.span.line, d.help] as const)
          .sort((a, b) => a[1] - b[1]),
      ).toEqual([
        ['eslint(no-restricted-imports)', 1, expectedRootMessage],
        ['eslint(no-restricted-imports)', 2, expectedCompatMessage],
        ['eslint(no-restricted-imports)', 3, expectedCompatMessage],
      ])

      expect(test.lint(allowedSource, file)).toEqual([])
    }
  } finally {
    test.close()
  }
})
