import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lintFixture = (source: string) => lintRule('no-manual-query-key-concat', source)

it('reports queryKey arrays that append segments to a generated key', () => {
  const diagnostics = lintFixture(
    [
      'queryOptions({ queryKey: [...webAppQuery.account.profile.get.queryKey(), authSession] })',
      "queryOptions({ queryKey: [...webAppQuery.me.connections.key(), 'provider', id] })",
      'useQuery({ queryKey: [...consoleQuery.apps.get.key({ type: "query" }), page], queryFn })',
      'useInfiniteQuery({ queryKey: [...marketplaceQuery.plugins.infiniteKey(), q], queryFn })',
      "const o = { 'queryKey': [scope, ...consoleQuery.datasets.get.queryKey({ input })] }",
      'const p = { queryKey: [...consoleQuery.apps.get.queryKey(), id] as const }',
      'const q = { queryKey: [...consoleQuery.apps.byAppId.get.queryKey({ input })!, id] }',
      'const r = { queryKey: [...consoleQuery.a.key(), ...consoleQuery.b.key()] }',
    ].join('\n'),
  )
  expect(diagnostics).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
})

it('allows generated keys, plain keys, and concatenation outside queryKey', () => {
  expect(
    lintFixture(
      [
        'useQuery(consoleQuery.apps.get.queryOptions({ input }))',
        'queryOptions({ queryKey: consoleQuery.apps.get.queryKey({ input }), queryFn })',
        // A lone spread copies the generated key without adding segments.
        'queryOptions({ queryKey: [...consoleQuery.apps.get.queryKey({ input })], queryFn })',
        "queryOptions({ queryKey: ['local', id], queryFn })",
        'queryOptions({ queryKey: [...baseKey, id], queryFn })',
        'queryOptions({ queryKey: [...localKeys.list(), id], queryFn })',
        // Only generated key factories count; other members of the utils do not build keys.
        'queryOptions({ queryKey: [...consoleQuery.apps.get.call(), id], queryFn })',
        // Prefix lists for invalidation are not a `queryKey` option.
        'invalidateQueryKeys(client, [[...consoleQuery.apps.get.key(), id]])',
        'const keys = [...consoleQuery.apps.get.key(), id]',
        'const { queryKey } = options',
      ].join('\n'),
    ),
  ).toEqual([])
})
