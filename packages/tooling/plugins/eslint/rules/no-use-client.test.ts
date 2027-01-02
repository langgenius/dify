import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'

function lintFixture(source: string, fix = false) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-no-use-client-'))
  try {
    writeFileSync(
      join(directory, 'plugin.mjs'),
      `export { default } from ${JSON.stringify(require.resolve('../index.ts'))};`,
    )
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: ['./plugin.mjs'],
        rules: { 'dify/no-use-client': 'error' },
      }),
    )
    writeFileSync(join(directory, 'fixture.tsx'), source)
    const result = spawnSync(
      process.execPath,
      [
        oxlintBin,
        '--config',
        join(directory, '.oxlintrc.json'),
        '--format',
        'json',
        ...(fix ? ['--fix'] : []),
        'fixture.tsx',
      ],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return {
      codes: (JSON.parse(result.stdout).diagnostics as Array<{ code: string }>).map(
        ({ code }) => code,
      ),
      output: readFileSync(join(directory, 'fixture.tsx'), 'utf8'),
    }
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it.each([
  "'use client'\n\nexport const a = 1\n",
  '"use client";\nexport const a = 1\n',
  "// comment\n'use strict'\n'use client'\nexport const a = 1\n",
])('reports the directive in %j', (source) => {
  expect(lintFixture(source).codes).toEqual(['dify(no-use-client)'])
})

it('removes the directive and the blank lines after it', () => {
  expect(lintFixture("'use client'\n\nexport const a = 1\n", true)).toEqual({
    codes: [],
    output: 'export const a = 1\n',
  })
})

it('ignores other directives and strings outside the directive prologue', () => {
  expect(lintFixture("'use strict'\nexport const a = 'use client'\n'use client'\n").codes).toEqual(
    [],
  )
})
