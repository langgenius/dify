import type { DocumentListQuery } from '../route-query'
import { throttle, useQueryStates } from 'nuqs'
import { useCallback, useMemo } from 'react'
import {
  documentListParsers,
  sanitizeLimitValue,
  sanitizePageValue,
  sanitizeSortValue,
} from '../route-query'
import { sanitizeStatusValue } from '../status-filter'

// Search input updates can be frequent; throttle URL writes to reduce history/api churn.
const KEYWORD_URL_UPDATE_THROTTLE = throttle(300)

export function useDocumentListQueryState() {
  const [query, setQuery] = useQueryStates(documentListParsers)

  const updateQuery = useCallback(
    (updates: Partial<DocumentListQuery>) => {
      const patch = { ...updates }
      if ('page' in patch && patch.page !== undefined) patch.page = sanitizePageValue(patch.page)
      if ('limit' in patch && patch.limit !== undefined)
        patch.limit = sanitizeLimitValue(patch.limit)
      if ('status' in patch) patch.status = sanitizeStatusValue(patch.status)
      if ('sort' in patch) patch.sort = sanitizeSortValue(patch.sort)
      if ('keyword' in patch && typeof patch.keyword === 'string' && patch.keyword.trim() === '')
        patch.keyword = ''

      // If keyword is part of this patch (even with page reset), treat it as a search update:
      // use replace to avoid creating a history entry per input-driven change.
      if ('keyword' in patch) {
        setQuery(patch, {
          history: 'replace',
          limitUrlUpdates: patch.keyword === '' ? undefined : KEYWORD_URL_UPDATE_THROTTLE,
        })
        return
      }

      setQuery(patch, { history: 'push' })
    },
    [setQuery],
  )

  const resetQuery = useCallback(() => {
    setQuery(null, { history: 'replace' })
  }, [setQuery])

  return useMemo(
    () => ({
      query,
      updateQuery,
      resetQuery,
    }),
    [query, updateQuery, resetQuery],
  )
}
