import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'

function lintFixture(source: string) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-prefer-invalidate-query-keys-'))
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
        rules: { 'dify/prefer-invalidate-query-keys': 'error' },
      }),
    )
    writeFileSync(join(directory, 'fixture.ts'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.ts'],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return (
      JSON.parse(result.stdout).diagnostics as Array<{
        code: string
        labels: { span: { line: number } }[]
      }>
    ).map((diagnostic) => ({
      code: diagnostic.code,
      line: diagnostic.labels[0]!.span.line,
    }))
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports direct and aliased invalidateQueries calls', () => {
  const diagnostics = lintFixture(
    [
      'client.invalidateQueries({ queryKey })',
      'context.client.invalidateQueries({ queryKey, exact: true })',
      'client?.invalidateQueries({ queryKey })',
      "client['invalidateQueries']({ queryKey })",
      'const { invalidateQueries } = client',
      'invalidateQueries({ queryKey })',
      'const { invalidateQueries: inv } = client',
      'inv({ queryKey })',
      'const invalidate = context.client.invalidateQueries',
      'invalidate({ queryKey })',
      ';(client.invalidateQueries)({ queryKey })',
      "client.invalidateQueries({ queryKey, predicate: () => true, refetchType: 'none' })",
      'client.invalidateQueries({ queryKey }, { cancelRefetch: false, throwOnError: true })',
      'client.invalidateQueries?.({ queryKey })',
    ].join('\n'),
  )

  expect(diagnostics).toEqual([
    { code: 'dify(prefer-invalidate-query-keys)', line: 1 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 2 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 3 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 4 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 6 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 8 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 10 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 11 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 12 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 13 },
    { code: 'dify(prefer-invalidate-query-keys)', line: 14 },
  ])
})

it('allows invalidateQueryKeys, other query client methods, and unrelated local functions', () => {
  const diagnostics = lintFixture(
    [
      'invalidateQueryKeys(client, [queryKey])',
      "invalidateQueryKeys(client, [queryKey], { exact: true, predicate: () => true, refetchType: 'none' })",
      'invalidateQueryKeys(client, [queryKey], { cancelRefetch: false, throwOnError: true })',
      'client.cancelQueries({ queryKey })',
      'client.resetQueries({ queryKey })',
      'client.removeQueries({ queryKey })',
      'function invalidateQueries() {}',
      'invalidateQueries()',
      'function shadowed() {',
      '  const { invalidateQueries } = client',
      '  {',
      '    const invalidateQueries = () => {}',
      '    invalidateQueries()',
      '  }',
      '}',
      '// oxlint-disable-next-line dify/prefer-invalidate-query-keys -- intentionally uses unsupported filter option',
      'client.invalidateQueries({ queryKey, stale: true })',
    ].join('\n'),
  )

  expect(diagnostics).toEqual([])
})
