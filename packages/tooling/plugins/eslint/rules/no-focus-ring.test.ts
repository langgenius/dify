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
  const directory = mkdtempSync(join(tmpdir(), 'dify-no-focus-ring-'))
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
        rules: { 'dify/no-focus-ring': 'error' },
      }),
    )
    writeFileSync(join(directory, 'fixture.tsx'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.tsx'],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return (
      JSON.parse(result.stdout).diagnostics as Array<{ labels: { span: { line: number } }[] }>
    ).map((diagnostic) => diagnostic.labels[0]!.span.line)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports focus-variant ring utilities across JSX attributes, cn/cva helpers, and class constants', () => {
  expect(
    lintFixture(
      [
        'const a = <button className="rounded-md focus-visible:ring-2 focus-visible:ring-state-accent-solid" />',
        'const b = <button className="focus-visible:ring-inset" />',
        'const c = <button className="focus-visible:inset-ring-2 focus-visible:inset-ring-state-accent-solid" />',
        'const d = <input className="focus:ring-0" />',
        'const e = <div className="focus-within:ring-2 focus-within:ring-state-accent-solid" />',
        'const f = <li className="has-[>a:focus-visible]:after:inset-ring-2" />',
        'const g = <span className="has-focus-visible:ring-2" />',
        'const h = <Trigger triggerClassName="focus-visible:ring-0" />',
        'const itemClassName = "focus-visible:ring-1 focus-visible:ring-components-input-border-active"',
        'const merged = cn("flex", active && "focus:inset-ring-1")',
        'const styled = cva(["inline-flex"], { variants: { size: { sm: "focus-visible:ring-2" } } })',
        'const callback = <Trigger className={(state) => (state.open ? "focus-visible:ring-2" : "outline-none")} />',
        'const hasNot = <div className="has-not-focus:ring-2" />',
        'const concat = <div className={"flex " + "focus-visible:ring-2"} />',
      ].join('\n'),
    ),
  ).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])
})

it('allows outline focus indicators and non-focus ring utilities', () => {
  expect(
    lintFixture(
      [
        'const a = <button className="outline-offset-0 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid" />',
        'const b = <button className="focus-visible:-outline-offset-2" />',
        'const c = <div className="ring-1 ring-state-accent-solid ring-inset data-checked:ring-2 hover:ring-1" />',
        'const d = <div className="inset-ring-[0.5px] inset-ring-components-button-primary-border" />',
        'const e = <li className="has-[>a:focus-visible]:after:outline-2 has-[>a:focus-visible]:after:-outline-offset-2 has-[>a:focus-visible]:after:outline-solid" />',
        `const f = <div className="[&[data-label=':focus']]:ring-2" />`,
        'const label = "focus-visible:ring-2"',
      ].join('\n'),
    ),
  ).toEqual([])
})
