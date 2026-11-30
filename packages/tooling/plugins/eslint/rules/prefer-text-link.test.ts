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
  const directory = mkdtempSync(join(tmpdir(), 'dify-prefer-text-link-'))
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
        rules: { 'dify/prefer-text-link': 'error' },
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

it('reports anchors and router links styled as text links', () => {
  expect(
    lintFixture(
      [
        'import Link from "next/link";',
        'import RouterLink from "@/next/link";',
        '<a className="text-text-accent hover:underline" href="/a">A</a>;',
        '<Link className={cn("system-xs-medium", "text-text-accent-secondary")} href="/b">B</Link>;',
        '<Trans components={{ link: <a className={cn("text-text-accent", x)} href="/c" /> }} />;',
        '<Link className="text-text-accent-light-mode-only" href="/d">D</Link>;',
        '<RouterLink className="!text-text-accent" href="/e">E</RouterLink>;',
      ].join('\n'),
    ),
  ).toEqual([3, 4, 5, 6, 7])
})

it('allows state styling and other link styles', () => {
  expect(
    lintFixture(
      [
        'import Link from "next/link";',
        '<a className="text-text-tertiary hover:text-text-accent" href="/a">A</a>;',
        '<a className={buttonVariants({ variant: "secondary" })} href="/b">B</a>;',
        '<span className="text-text-accent">C</span>;',
        '<Link className={cn("px-2", active ? "text-text-accent" : "text-text-secondary")} href="/d">D</Link>;',
        '<Link className={cn("px-2", active && "text-text-accent-light-mode-only")} href="/e">E</Link>;',
        '<Link className={cn({ "text-text-accent": active })} href="/f">F</Link>;',
        '<IconLink className="size-4 text-text-accent" />;',
      ].join('\n'),
    ),
  ).toEqual([])
})

it('keeps TextLink render to bare router link elements', () => {
  expect(
    lintFixture(
      [
        'import Link from "@/next/link";',
        '<TextLink render={<button type="button" />}>A</TextLink>;',
        '<TextLink render={<Button />}>B</TextLink>;',
        '<TextLink render={(props) => <Link {...props} href="/c" />}>C</TextLink>;',
        '<TextLink render={<Link href="/d" target="_blank" />}>D</TextLink>;',
        '<TextLink render={<Link href="/e" className="px-1" />}>E</TextLink>;',
        '<TextLink render={<Link href="/f">Inner</Link>} />;',
        '<TextLink render={<Link href="/g" {...rest} />}>G</TextLink>;',
        '<TextLink render={<TextLink href="/h" />}>H</TextLink>;',
        '<TextLink target="_blank" render={<Link href="/i" />}>I</TextLink>;',
      ].join('\n'),
    ),
  ).toEqual([2, 3, 4, 5, 6, 7, 8, 9])
})

it('keeps form field help links on FieldHelpLink', () => {
  expect(
    lintFixture(
      [
        '<FieldDescription>Hint <TextLink href="/a" target="_blank">A</TextLink></FieldDescription>;',
        '<Form fieldMoreInfo={(item) => <TextLink href={item.url} target="_blank">B</TextLink>} />;',
        '<FieldDescription>Hint <FieldHelpLink href="/c" target="_blank">C</FieldHelpLink></FieldDescription>;',
        '<FieldHelpLink render={<button type="button" />}>D</FieldHelpLink>;',
      ].join('\n'),
    ),
  ).toEqual([1, 2, 4])
})
