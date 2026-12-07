import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { stylingContractRules } from '../../lint.config'

function restyledClasses(source: string) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-badge-contract-'))
  try {
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: [require.resolve('@shadcn/lint')],
        rules: stylingContractRules,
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
    return (JSON.parse(result.stdout).diagnostics as Array<{ message: string }>).map(
      (diagnostic) => diagnostic.message.match(/^"([^"]+)"/)?.[1],
    )
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('allows placement, width limits, visibility, and tabular numerals on Badge', () => {
  expect(
    restyledClasses(`
      import { Badge } from '@langgenius/dify-ui/badge'
      const examples = <>
        <Badge />
        <Badge className="ms-1 me-0.5 shrink-0" />
        <Badge className="ms-auto max-w-full min-w-0 truncate tabular-nums" />
        <Badge className="absolute inset-e-2 top-1.5 z-1" />
        <Badge className="group-hover:hidden opacity-50 group-hover/card:opacity-100" />
      </>
    `),
  ).toEqual([])
})

it('rejects surface, spacing, height, radius, typography, and focus overrides on Badge', () => {
  const rejected = [
    'bg-state-warning-hover',
    'text-text-warning',
    'border-text-accent',
    'inset-ring-text-accent',
    'rounded-md',
    'px-1.5',
    'py-0.5',
    'gap-1',
    'h-4.5',
    'min-h-5',
    'size-4',
    'system-xs-medium',
    'text-xs',
    'font-semibold',
    'uppercase',
    'normal-case',
    'shadow-xs',
    'focus-visible:outline-2',
    'focus-visible:ring-2',
  ]
  expect(
    restyledClasses(`
      import { Badge as Tag } from '@langgenius/dify-ui/badge'
      const example = <Tag className="${rejected.join(' ')}" />
    `),
  ).toEqual(rejected)
})
