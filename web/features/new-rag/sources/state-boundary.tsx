import type { ReactNode } from 'react'
import type { SourceFilter } from './source-list-query-state'
import type { SourceSort } from './state'
import { useSetAtom } from 'jotai'
import { ScopeProvider } from 'jotai-scope'
import { useLayoutEffect } from 'react'
import {
  sourcesAwaitedOperationIdAtom,
  sourcesFilterAtom,
  sourcesKnowledgeSpaceIdAtom,
  sourcesSearchAtom,
  sourcesSessionAtoms,
  sourcesSortAtom,
} from './state'

function SourcesExternalInputsBridge({
  awaitedOperationId,
  children,
  filter,
  search,
  sort,
}: {
  awaitedOperationId: string | null
  children: ReactNode
  filter: SourceFilter
  search: string
  sort: SourceSort
}) {
  const setFilter = useSetAtom(sourcesFilterAtom)
  const setSearch = useSetAtom(sourcesSearchAtom)
  const setSort = useSetAtom(sourcesSortAtom)
  const setAwaitedOperationId = useSetAtom(sourcesAwaitedOperationIdAtom)

  useLayoutEffect(() => {
    setFilter(filter)
    setSearch(search)
    setSort(sort)
    setAwaitedOperationId(awaitedOperationId)
  }, [
    awaitedOperationId,
    filter,
    search,
    setAwaitedOperationId,
    setFilter,
    setSearch,
    setSort,
    sort,
  ])

  return children
}

export function SourcesStateBoundary({
  awaitedOperationId,
  children,
  filter,
  knowledgeSpaceId,
  search,
  sort,
}: {
  awaitedOperationId: string | null
  children: ReactNode
  filter: SourceFilter
  knowledgeSpaceId: string
  search: string
  sort: SourceSort
}) {
  return (
    <ScopeProvider
      key={knowledgeSpaceId}
      atoms={[
        [sourcesKnowledgeSpaceIdAtom, knowledgeSpaceId],
        [sourcesFilterAtom, filter],
        [sourcesSearchAtom, search],
        [sourcesSortAtom, sort],
        [sourcesAwaitedOperationIdAtom, awaitedOperationId],
        ...sourcesSessionAtoms,
      ]}
      name="SourcesPage"
    >
      <SourcesExternalInputsBridge
        awaitedOperationId={awaitedOperationId}
        filter={filter}
        search={search}
        sort={sort}
      >
        {children}
      </SourcesExternalInputsBridge>
    </ScopeProvider>
  )
}
