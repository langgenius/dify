import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'

/** Lints `source` with one `dify/*` rule in the real Oxlint runtime and returns the reported lines. */
export function lintRule(rule: string, source: string, fileName = 'fixture.ts') {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), `dify-${rule}-`))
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
        rules: { [`dify/${rule}`]: 'error' },
      }),
    )
    writeFileSync(join(directory, fileName), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', fileName],
      { cwd: directory, encoding: 'utf8' },
    )
    if (result.error || (result.status !== 0 && result.status !== 1))
      throw new Error(`oxlint failed: ${result.error ?? result.stderr + result.stdout}`)
    return (
      JSON.parse(result.stdout).diagnostics as { labels: { span: { line: number } }[] }[]
    ).map((diagnostic) => diagnostic.labels[0]!.span.line)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}
