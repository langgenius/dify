import { webAppQuery } from '@/service/webapp'

export function connectionProvidersQueryOptions(authSession: number) {
  const input = (cursor: string | undefined) => ({ query: { limit: 100, cursor } })
  return webAppQuery.me.connections.get.infiniteOptions({
    input,
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page, _pages, cursor, cursors) => {
      const next = page.has_more ? page.next_cursor : null
      return next && next !== cursor && !cursors.includes(next) ? next : undefined
    },
    context: { authSession },
    meta: { errorToast: false },
    retry: false,
    gcTime: 0,
  })
}
