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
  const directory = mkdtempSync(join(tmpdir(), 'dify-prefer-fieldset-'))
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
        rules: { 'dify/prefer-fieldset': 'error' },
      }),
    )
    writeFileSync(join(directory, 'fixture.jsx'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.jsx'],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return (
      JSON.parse(result.stdout).diagnostics as Array<{
        labels: { span: { line: number } }[]
        message: string
      }>
    ).map((diagnostic) => ({
      line: diagnostic.labels[0]!.span.line,
      message: diagnostic.message,
    }))
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports native fieldset and legend elements, including inside render props', () => {
  const diagnostics = lintFixture(
    [
      '<fieldset disabled><legend>Group</legend></fieldset>;',
      '<fieldset className="contents" disabled={pending} />;',
      '<CheckboxGroup render={<fieldset disabled />}><legend className="sr-only">A</legend></CheckboxGroup>;',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([1, 1, 2, 3, 3])
  expect(diagnostics[0]?.message).toContain('Fieldset')
  expect(diagnostics[1]?.message).toContain('FieldsetLegend')
})

it('allows Fieldset and FieldsetLegend components and unrelated elements', () => {
  expect(
    lintFixture(
      [
        'import { Fieldset, FieldsetLegend } from "@langgenius/dify-ui/fieldset";',
        '<Fieldset disabled><FieldsetLegend>Group</FieldsetLegend></Fieldset>;',
        '<Fieldset render={<CheckboxGroup />}><FieldsetLegend className="sr-only">A</FieldsetLegend></Fieldset>;',
        '<Chart.legend />;',
        '<div />;',
      ].join('\n'),
    ),
  ).toEqual([])
})
