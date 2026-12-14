import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lintFixture = (source: string) => lintRule('prefer-keep-previous-data-for-key', source)
const IMPORT = "import { keepPreviousData } from '@tanstack/react-query'"

it('reports bare keepPreviousData on entity-scoped options', () => {
  const diagnostics = lintFixture(
    [
      IMPORT,
      'consoleQuery.apps.byAppId.logs.get.queryOptions({',
      '  input: { params: { app_id: appId }, query },',
      '  placeholderData: keepPreviousData,',
      '})',
      'consoleQuery.datasets.byDatasetId.documents.get.infiniteOptions({',
      '  input: (pageParam) => ({ params: { dataset_id: datasetId }, query: { page: pageParam } }),',
      '  placeholderData: keepPreviousData,',
      '})',
      'consoleQuery.agents.byId.get.queryOptions({',
      '  input: id ? { params: { id } } : skipToken,',
      '  placeholderData: enabled ? keepPreviousData : undefined,',
      '})',
      'consoleQuery.x.get.infiniteOptions({',
      "  input: (pageParam) => { return { params: { 'snippet_id': snippetId }, query: { pageParam } } },",
      '  placeholderData: keepPreviousData,',
      '})',
    ].join('\n'),
  )
  expect(diagnostics).toEqual([4, 8, 12, 16])
})

it('reports hooks that spread entity-scoped options', () => {
  const diagnostics = lintFixture(
    [
      "import { keepPreviousData as keepPrevious } from '@tanstack/react-query'",
      'useQuery({',
      '  ...consoleQuery.apps.byAppId.logs.get.queryOptions({ input: { params: { app_id: appId } } }),',
      '  placeholderData: keepPrevious,',
      '})',
      'const listOptions = consoleQuery.datasets.byDatasetId.segments.get.infiniteOptions({',
      '  input: (page) => ({ params: { dataset_id: datasetId, document_id: documentId }, query: { page } }),',
      '})',
      'useInfiniteQuery({ ...listOptions, placeholderData: keepPrevious })',
    ].join('\n'),
  )
  expect(diagnostics).toEqual([4, 9])
})

it('resolves hoisted input and params bindings', () => {
  const diagnostics = lintFixture(
    [
      IMPORT,
      'function useLogs(appId) {',
      '  const input = { params: { app_id: appId } }',
      '  return useQuery(consoleQuery.apps.byAppId.logs.get.queryOptions({',
      '    input,',
      '    placeholderData: keepPreviousData,',
      '  }))',
      '}',
      'function useDocuments(datasetId, query) {',
      '  const params = { dataset_id: datasetId }',
      '  return useQuery(consoleQuery.datasets.byDatasetId.documents.get.queryOptions({',
      '    input: { params, query },',
      '    placeholderData: keepPreviousData,',
      '  }))',
      '}',
      // Both hoisted, through an aliasing `const` and a callback.
      'function useSegments(datasetId) {',
      '  const params = { dataset_id: datasetId } as const',
      '  const base = { params }',
      '  const input = (page) => (enabled ? base : skipToken)',
      '  return useInfiniteQuery(consoleQuery.datasets.byDatasetId.segments.get.infiniteOptions({',
      '    input,',
      '    placeholderData: keepPreviousData,',
      '  }))',
      '}',
      // Workspace-wide inputs, shadowed names, reassignable bindings, and cycles stay quiet.
      'function useApps(query) {',
      '  const input = { query }',
      '  return useQuery(consoleQuery.apps.get.queryOptions({ input, placeholderData: keepPreviousData }))',
      '}',
      'const input = { params: { app_id: outerId } }',
      'function useShadowed(input) {',
      '  return useQuery(consoleQuery.apps.byAppId.get.queryOptions({ input, placeholderData: keepPreviousData }))',
      '}',
      'function useReassigned(appId) {',
      '  let params = { app_id: appId }',
      '  params = {}',
      '  return useQuery(consoleQuery.apps.get.queryOptions({ input: { params }, placeholderData: keepPreviousData }))',
      '}',
      'function useCycle() {',
      '  const a = b',
      '  const b = a',
      '  return useQuery(consoleQuery.apps.get.queryOptions({ input: a, placeholderData: keepPreviousData }))',
      '}',
    ].join('\n'),
  )
  expect(diagnostics).toEqual([6, 13, 22])
})

it('allows workspace-wide lists and key-scoped placeholders', () => {
  expect(
    lintFixture(
      [
        IMPORT,
        // Global workspace lists have no entity path param.
        'consoleQuery.apps.get.infiniteOptions({',
        '  input: (pageParam) => ({ query: { page: Number(pageParam), ...query } }),',
        '  placeholderData: keepPreviousData,',
        '})',
        'consoleQuery.datasets.get.queryOptions({ input: { query }, placeholderData: keepPreviousData })',
        'useQuery({ queryKey: ["search", q], queryFn, placeholderData: keepPreviousData })',
        'const listOptions = consoleQuery.externalAgents.get.infiniteOptions({',
        '  input: (page) => rosterQueryInput(Number(page), tagIds),',
        '})',
        'useInfiniteQuery({ ...listOptions, placeholderData: keepPreviousData })',
        // Filters named like IDs under `query` and non-ID path params do not switch the entity.
        'consoleQuery.apps.get.queryOptions({ input: { query: { tag_id: tagId } }, placeholderData: keepPreviousData })',
        'consoleQuery.plugins.byCategory.get.queryOptions({ input: { params: { category } }, placeholderData: keepPreviousData })',
        // The recommended form and static placeholders.
        'consoleQuery.apps.byAppId.logs.get.queryOptions({',
        '  input: { params: { app_id: appId }, query },',
        '  placeholderData: keepPreviousDataForKey(consoleQuery.apps.byAppId.logs.get.key({ type: "query" })),',
        '})',
        'consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } }, placeholderData: initialApp })',
        // Spreads that cannot be resolved to an options factory in scope.
        'useQuery({ ...unknownOptions, placeholderData: keepPreviousData })',
        'function f(listOptions) { return useQuery({ ...listOptions, placeholderData: keepPreviousData }) }',
      ].join('\n'),
    ),
  ).toEqual([])
})

it('resolves the placeholder binding instead of matching its name', () => {
  expect(
    lintFixture(
      [
        // A local `keepPreviousData` that holds the recommended key-scoped placeholder.
        'const keepPreviousData = keepPreviousDataForKey(entityKey)',
        'consoleQuery.apps.byAppId.logs.get.queryOptions({',
        '  input: { params: { app_id: appId }, query },',
        '  placeholderData: keepPreviousData,',
        '})',
      ].join('\n'),
    ),
  ).toEqual([])
  expect(
    lintFixture(
      [
        "import { keepPreviousData as keepPrevious } from '@tanstack/react-query'",
        "import { keepPreviousData } from './placeholder'",
        'consoleQuery.apps.byAppId.logs.get.queryOptions({',
        '  input: { params: { app_id: appId } },',
        '  placeholderData: keepPreviousData,',
        '})',
        // The imported alias is shadowed by a key-scoped placeholder.
        'function useLogs(appId) {',
        '  const keepPrevious = keepPreviousDataForKey(entityKey)',
        '  return useQuery(consoleQuery.apps.byAppId.logs.get.queryOptions({',
        '    input: { params: { app_id: appId } },',
        '    placeholderData: keepPrevious,',
        '  }))',
        '}',
        // The same alias outside the shadowing scope is still TanStack's.
        'consoleQuery.apps.byAppId.logs.get.queryOptions({',
        '  input: { params: { app_id: appId } },',
        '  placeholderData: keepPrevious,',
        '})',
      ].join('\n'),
    ),
  ).toEqual([16])
})
