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
  const directory = mkdtempSync(join(tmpdir(), 'dify-text-link-contract-'))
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

it('lets callers place TextLink and set its type but not restyle it', () => {
  for (const source of ['@langgenius/dify-ui/text-link', '@/app/components/base/text-link']) {
    expect(
      restyledClasses(`
        import { TextLink } from '${source}'
        const examples = <>
          <TextLink href="/a" className="ms-1 inline-flex shrink-0 items-center gap-1 system-xs-medium" />
          <TextLink href="/b" className="text-text-secondary underline no-underline underline-offset-4 decoration-2 focus-visible:outline-1 focus-visible:ring-1 rounded-md" />
        </>
      `),
    ).toEqual([
      'text-text-secondary',
      'underline',
      'no-underline',
      'underline-offset-4',
      'decoration-2',
      'focus-visible:outline-1',
      'focus-visible:ring-1',
      'rounded-md',
    ])
  }
})
