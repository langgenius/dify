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
  const directory = mkdtempSync(join(tmpdir(), 'dify-redundant-cursor-pointer-'))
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
        rules: { 'dify/no-redundant-cursor-pointer': 'error' },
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
      JSON.parse(result.stdout).diagnostics as Array<{ labels: { span: { line: number } }[] }>
    ).map((diagnostic) => diagnostic.labels[0]!.span.line)
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports cursor-pointer on buttons, links, and dify-ui buttons', () => {
  expect(
    lintFixture(
      [
        'import { Button } from "@langgenius/dify-ui/button"',
        'import { IconButton as Icon } from "@langgenius/dify-ui/icon-button"',
        'const a = <button className="flex cursor-pointer" />',
        'const b = <a href="/" className={`p-1 cursor-pointer $' + '{x}`} />',
        'const c = <Button className={cn("p-1", active && "cursor-pointer")} />',
        'const d = <Icon className={cn(disabled ? "cursor-not-allowed" : "cursor-pointer")} />',
      ].join('\n'),
    ),
  ).toEqual([3, 4, 5, 6])
})

it('allows cursor-pointer elsewhere and other cursor classes on buttons', () => {
  expect(
    lintFixture(
      [
        'import { Button } from "./button"',
        'const a = <div className="cursor-pointer" onClick={f} />',
        'const b = <label className="cursor-pointer" />',
        'const c = <a className="cursor-pointer" onClick={f} />',
        'const d = <Button className="cursor-pointer" />',
        'const e = <button className="cursor-not-allowed data-unchecked:cursor-pointer" />',
        'const f = <button className={cn("cursor-default", active && "cursor-pointer")} />',
        'const g = <a href={url || undefined} className="cursor-pointer" />',
      ].join('\n'),
    ),
  ).toEqual([])
})
