import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it, vi } from 'vite-plus/test'

// Each case starts several real Oxlint processes, which can exceed the default 5s on CI.
vi.setConfig({ testTimeout: 15_000 })

const rules = new Set([
  'better-tailwindcss/enforce-canonical-classes',
  'better-tailwindcss/no-restricted-classes',
])

async function fixture({ canonical }: { canonical: boolean }) {
  vi.stubEnv('TAILWIND_CANONICAL_CLASSES', String(canonical))
  vi.resetModules()
  const { lintConfig } = await import('./lint.config.ts')
  vi.unstubAllEnvs()

  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-has-variant-'))
  writeFileSync(
    join(directory, '.oxlintrc.json'),
    JSON.stringify({
      categories: { correctness: 'off' },
      jsPlugins: lintConfig.jsPlugins.filter(
        (plugin) =>
          typeof plugin === 'string' && plugin.includes('eslint-plugin-better-tailwindcss'),
      ),
      settings: { 'better-tailwindcss': lintConfig.settings['better-tailwindcss'] },
      overrides: lintConfig.overrides.filter((override) =>
        Object.keys(override.rules).some((rule) => rules.has(rule)),
      ),
    }),
  )
  return {
    close: () => rmSync(directory, { recursive: true, force: true }),
    lint(className: string, file = 'web/example.tsx', flags: string[] = []) {
      const target = join(directory, file)
      mkdirSync(dirname(target), { recursive: true })
      writeFileSync(target, `<div className="${className}" />`)
      const result = spawnSync(
        process.execPath,
        [oxlintBin, '--config', '.oxlintrc.json', '--format', 'json', ...flags, file],
        { cwd: directory, encoding: 'utf8' },
      )
      expect(result.error).toBeUndefined()
      expect([0, 1], result.stderr + result.stdout).toContain(result.status)
      return {
        codes: (JSON.parse(result.stdout).diagnostics as { code: string }[]).map((d) => d.code),
        source: readFileSync(target, 'utf8'),
      }
    },
  }
}

it('rejects universal child variants after has-* in Web, Dify UI, and its docs', async () => {
  const test = await fixture({ canonical: false })
  try {
    for (const file of [
      'web/example.tsx',
      'packages/dify-ui/src/example.tsx',
      'packages/dify-ui-docs/src/example.tsx',
    ]) {
      expect(test.lint('has-[>input:disabled]:*:data-align:flex', file).codes, file).toEqual([
        'better-tailwindcss(no-restricted-classes)',
      ])
    }
    const chained =
      'has-[>input:enabled[readonly]]:*:data-align:flex hover:has-focus-visible:**:data-align:flex group-has-data-open/card:*:flex not-has-[a]:hover:*:flex'
    expect(test.lint(chained).codes).toHaveLength(4)
  } finally {
    test.close()
  }
})

it('allows named targets, plain has-* variants, and unrelated child variants', async () => {
  const test = await fixture({ canonical: false })
  try {
    expect(
      test.lint(
        'has-[>input:disabled]:[&>[data-align]]:flex has-data-popup-open:flex group-has-data-open/card:flex *:data-align:flex data-has-overflow-x:*:flex',
      ).codes,
    ).toEqual([])
  } finally {
    test.close()
  }
})

it('keeps named targets after has-* when canonical classes are fixed', async () => {
  const test = await fixture({ canonical: true })
  try {
    const kept =
      'has-[>input:disabled]:[&>[data-align]]:flex has-[>input:enabled[readonly]]:[&_[data-align]]:flex'
    const result = test.lint(`${kept} [&>[data-align]]:flex`, undefined, ['--fix'])
    expect(result.source).toBe(`<div className="${kept} *:data-align:flex" />`)
    expect(result.codes).toEqual([])
  } finally {
    test.close()
  }
})
