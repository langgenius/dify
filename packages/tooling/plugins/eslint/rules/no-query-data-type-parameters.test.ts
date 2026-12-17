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
  const directory = mkdtempSync(join(tmpdir(), 'dify-no-query-data-type-parameters-'))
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
        rules: { 'dify/no-query-data-type-parameters': 'error' },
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

it('reports explicit type arguments on TanStack Query hooks', () => {
  const diagnostics = lintFixture(
    [
      "import { useInfiniteQuery, useMutation, useQuery, useQuery as useAliasedQuery, useSuspenseInfiniteQuery, useSuspenseQuery } from '@tanstack/react-query'",
      "import * as ReactQuery from '@tanstack/react-query'",
      'useQuery<Foo>(options)',
      'useSuspenseQuery<Foo, Error>(options)',
      'useInfiniteQuery<Foo>(options)',
      'useSuspenseInfiniteQuery<Foo>(options)',
      'useMutation<Foo, Error, Bar>(options)',
      'useAliasedQuery<Foo>(options)',
      'ReactQuery.useQuery<Foo>(options)',
    ].join('\n'),
  )

  expect(diagnostics).toEqual(
    Array.from({ length: 7 }, (_, index) => ({
      code: 'dify(no-query-data-type-parameters)',
      line: index + 3,
    })),
  )
})

it('reports explicit type arguments on getQueryData and setQueryData', () => {
  const diagnostics = lintFixture(
    [
      'queryClient.getQueryData<Foo>(key)',
      'context.client.setQueryData<Foo>(key, value)',
      'queryClient?.getQueryData<Foo>(key)',
      "queryClient['setQueryData']<Foo>(key, value)",
      'queryClient',
      '  .getQueryData<Foo>(key)',
    ].join('\n'),
  )

  expect(diagnostics).toEqual([
    { code: 'dify(no-query-data-type-parameters)', line: 1 },
    { code: 'dify(no-query-data-type-parameters)', line: 2 },
    { code: 'dify(no-query-data-type-parameters)', line: 3 },
    { code: 'dify(no-query-data-type-parameters)', line: 4 },
    { code: 'dify(no-query-data-type-parameters)', line: 6 },
  ])
})

it('allows inferred query hooks, multi-query filter methods, and unrelated or shadowed hooks', () => {
  const diagnostics = lintFixture(
    [
      "import { useInfiniteQuery, useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'",
      "import { useQuery as useOtherQuery } from './other'",
      'useQuery(options)',
      'useSuspenseQuery(options)',
      'useInfiniteQuery(options)',
      'useMutation(options)',
      'queryClient.getQueryData(key)',
      'queryClient.setQueryData(key, value)',
      'queryClient.setQueriesData<Foo>({ queryKey: prefixKey }, updater)',
      'queryClient.getQueriesData<Foo>({ queryKey: prefixKey })',
      'useOtherQuery<Foo>(options)',
      'unimportedUseQuery<Foo>(options)',
      'function shadowed() {',
      '  const useQuery = <T,>(arg: T) => arg',
      '  return useQuery<string>("ok")',
      '}',
    ].join('\n'),
  )

  expect(diagnostics).toEqual([])
})

it('supports oxlint-disable-next-line for legitimate untagged exceptions', () => {
  const diagnostics = lintFixture(
    [
      '// oxlint-disable-next-line dify/no-query-data-type-parameters -- key is dynamically constructed without DataTag',
      'queryClient.getQueryData<Foo>(dynamicKey)',
    ].join('\n'),
  )

  expect(diagnostics).toEqual([])
})
