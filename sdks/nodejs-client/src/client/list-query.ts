import type { QueryParams } from '../types/common'
import { ensureOptionalInt, ensureOptionalString } from './validation'

type ListOptions = {
  page?: number
  limit?: number
  keyword?: string | null
}

export function buildListQuery(options?: ListOptions): QueryParams {
  const { page, limit, keyword } = options ?? {}
  ensureOptionalInt(page, 'page')
  ensureOptionalInt(limit, 'limit')
  // An empty keyword is an explicit filter, while null and undefined omit it.
  if (keyword !== '') {
    ensureOptionalString(keyword, 'keyword')
  }
  return { page, limit, keyword: keyword ?? undefined }
}
