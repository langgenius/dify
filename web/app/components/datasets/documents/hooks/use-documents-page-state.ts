import type { SortType } from '@/app/components/datasets/documents/status-filter'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useState } from 'react'
import { normalizeStatusForQuery, sanitizeStatusValue } from '../status-filter'
import { useDocumentListQueryState } from './use-document-list-query-state'

export function useDocumentsPageState() {
  const { query, updateQuery } = useDocumentListQueryState()

  const inputValue = query.keyword
  const debouncedSearchValue = useDebouncedValue(query.keyword, 500)

  const statusFilterValue = sanitizeStatusValue(query.status)
  const sortValue = query.sort
  const normalizedStatusFilterValue = normalizeStatusForQuery(statusFilterValue)

  const currPage = query.page - 1
  const limit = query.limit

  const [selectedIds, setSelectedIds] = useState<string[]>([])

  const handlePageChange = (newPage: number) => {
    updateQuery({ page: newPage + 1 })
  }

  const handleLimitChange = (newLimit: number) => {
    updateQuery({ limit: newLimit, page: 1 })
  }

  const handleInputChange = (value: string) => {
    if (value !== query.keyword) setSelectedIds([])
    updateQuery({ keyword: value, page: 1 })
  }

  const handleStatusFilterChange = (value: string) => {
    const selectedValue = sanitizeStatusValue(value)
    setSelectedIds([])
    updateQuery({ status: selectedValue, page: 1 })
  }

  const handleStatusFilterClear = () => {
    if (statusFilterValue === 'all') return
    setSelectedIds([])
    updateQuery({ status: 'all', page: 1 })
  }

  const handleSortChange = (value: SortType) => {
    if (value === sortValue) return
    updateQuery({ sort: value, page: 1 })
  }

  return {
    inputValue,
    debouncedSearchValue,
    handleInputChange,

    statusFilterValue,
    sortValue,
    normalizedStatusFilterValue,
    handleStatusFilterChange,
    handleStatusFilterClear,
    handleSortChange,

    currPage,
    limit,
    handlePageChange,
    handleLimitChange,

    selectedIds,
    setSelectedIds,
  }
}
