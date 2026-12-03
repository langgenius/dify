import type { SortedResult } from 'fumadocs-core/search'

async function searchDocs(query: string): Promise<SortedResult[]> {
  const { staticClient } = await import('fumadocs-core/search/client/orama-static')
  return staticClient({ from: '/search.json' }).search(query)
}

export { searchDocs }
