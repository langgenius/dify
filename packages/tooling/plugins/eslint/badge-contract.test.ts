import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { stylingContractRules } from '../../lint.config'

function lintFixture(source: string) {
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
    return JSON.parse(result.stdout).diagnostics as Array<{ message: string }>
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('allows placement, width bounds, flex-item shrinking, and visibility on Badge and FileTreeBadge', () => {
  const diagnostics = lintFixture(`
    import { Badge } from '@langgenius/dify-ui/badge'
    import { FileTreeBadge } from '@langgenius/dify-ui/file-tree'
    const examples = <>
      <Badge />
      <Badge className="ms-1 me-0.5 shrink-0" />
      <Badge className="ms-auto max-w-full min-w-0 shrink" />
      <Badge className="absolute inset-e-2 top-1.5 z-1" />
      <Badge className="group-hover:hidden opacity-50 group-hover/card:opacity-100" />
      <FileTreeBadge className="ms-0" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects surface, spacing, geometry, typography, wrapping, distortion, and focus overrides on Badge', () => {
  const rejected = [
    'bg-state-warning-hover',
    'hover:bg-state-base-hover',
    'dark:text-text-primary',
    'bg-state-warning-hover!',
    '!bg-state-warning-hover',
    'text-text-warning',
    'border-text-accent',
    'inset-ring-text-accent',
    'rounded-md',
    'px-1.5',
    'py-0.5',
    'gap-1',
    'w-20',
    'h-4.5',
    'hover:h-5',
    'h-5!',
    'min-h-5',
    'max-h-5',
    'size-4',
    'block-4',
    'min-block-4',
    'max-block-4',
    '[height:32px]',
    'hover:[height:32px]',
    '[height:32px]!',
    '![height:32px]',
    'md:[width:100px]',
    '[background:red]',
    '[background-image:linear-gradient(red,blue)]',
    'hover:[background-image:linear-gradient(red,blue)]',
    '[--tw-inset-ring-shadow:none]',
    'aspect-square',
    'scale-125',
    'self-stretch',
    'flex-1',
    'grow',
    'flex-col',
    'items-start',
    'justify-start',
    'block',
    'flow-root',
    'box-content',
    'whitespace-normal',
    'overflow-hidden',
    'truncate',
    'tabular-nums',
    'system-xs-medium',
    'text-xs',
    'font-semibold',
    'uppercase',
    'normal-case',
    'shadow-xs',
    '[aspect-ratio:2/1]',
    '[scale:2]',
    '[zoom:2]',
    '[display:block]',
    '[overflow:hidden]',
    '[--spacing:1rem]',
    '[--color-components-badge-bg-dimm:red]',
    'transform-[scale(2)]',
    '[transform:scale(2)]',
    'table-cell',
    'place-items-start',
    'contain-size',
    'forced-color-adjust-none',
    "content-['x']",
    "before:content-['x']",
    "hover:before:content-['x']",
    "dark:after:content-['x']",
    '[&::BEFORE]:absolute',
    '[&>span]:hidden',
    'focus-visible:outline-2',
    'focus-visible:ring-2',
  ]
  const diagnostics = lintFixture(`
    import { Badge as Tag } from '@langgenius/dify-ui/badge'
    const example = <Tag className="${rejected.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected) {
    expect(
      diagnostics.some(
        ({ message }) =>
          message.includes(`"${className}"`) &&
          message.includes('is outside the Badge styling contract.'),
      ),
      `Expected diagnostic for "${className}"`,
    ).toBe(true)
  }
})

it('enforces the same contract on FileTreeBadge, helpers, spreads, and wrappers while ignoring unrelated imports', () => {
  const diagnostics = lintFixture(`
    import { Badge } from '@langgenius/dify-ui/badge'
    import { cn } from '@langgenius/dify-ui/cn'
    import { FileTreeBadge } from '@langgenius/dify-ui/file-tree'
    import { Badge as LocalBadge } from './feature'
    const surface = 'bg-red-500'
    const spreadProps = { className: 'px-2' }
    function WrappedBadge({ className }: { className?: string }) {
      return <Badge className={className}>Wrapped</Badge>
    }
    const examples = <>
      <Badge className={cn('ms-1', surface)} />
      <Badge {...spreadProps} />
      <FileTreeBadge className="ms-0 gap-0.5 px-1 py-0.5" />
      <WrappedBadge className="rounded-full" />
      <LocalBadge className="bg-red-500 px-2 h-8" />
    </>
  `)
  expect(diagnostics).toHaveLength(6)
  expect(diagnostics.some(({ message }) => message.includes('"bg-red-500"'))).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"px-2"'))).toBe(true)
  expect(
    diagnostics.some(
      ({ message }) =>
        message.includes('"gap-0.5"') &&
        message.includes('is outside the FileTreeBadge styling contract.'),
    ),
  ).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"px-1"'))).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"py-0.5"'))).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"rounded-full"'))).toBe(true)
})
