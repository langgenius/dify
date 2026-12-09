import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'

export type SegmentStatusFilterValue = 'all' | 0 | 1

export type SegmentStatusFilterOption = {
  value: SegmentStatusFilterValue
  name: string
}

type UseSearchFilterReturn = {
  inputValue: string
  searchValue: string
  selectedStatus: boolean | 'all'
  statusList: SegmentStatusFilterOption[]
  selectDefaultValue: SegmentStatusFilterValue
  handleInputChange: (value: string) => void
  onChangeStatus: (item: SegmentStatusFilterOption) => void
  onClearFilter: () => void
  resetPage: () => void
}

type UseSearchFilterOptions = {
  onPageChange: (page: number) => void
}

export const useSearchFilter = (options: UseSearchFilterOptions): UseSearchFilterReturn => {
  const { t } = useTranslation(['datasetDocuments'])
  const { onPageChange } = options

  const [inputValue, setInputValue] = useState<string>('')
  const [searchValue, setSearchValue] = useState<string>('')
  const [selectedStatus, setSelectedStatus] = useState<boolean | 'all'>('all')

  const statusList = useMemo<SegmentStatusFilterOption[]>(
    () => [
      { value: 'all', name: t(($) => $['list.index.all'], { ns: 'datasetDocuments' }) },
      { value: 0, name: t(($) => $['list.status.disabled'], { ns: 'datasetDocuments' }) },
      { value: 1, name: t(($) => $['list.status.enabled'], { ns: 'datasetDocuments' }) },
    ],
    [t],
  )

  const searchTimeout = useTimeout()

  const handleInputChange = useCallback(
    (value: string) => {
      setInputValue(value)
      searchTimeout.start(500, () => {
        setSearchValue(value)
        onPageChange(1)
      })
    },
    [onPageChange, searchTimeout],
  )

  const onChangeStatus = useCallback(
    ({ value }: SegmentStatusFilterOption) => {
      setSelectedStatus(value === 'all' ? 'all' : !!value)
      onPageChange(1)
    },
    [onPageChange],
  )

  const onClearFilter = useCallback(() => {
    searchTimeout.clear()
    setInputValue('')
    setSearchValue('')
    setSelectedStatus('all')
    onPageChange(1)
  }, [onPageChange, searchTimeout])

  const resetPage = useCallback(() => {
    onPageChange(1)
  }, [onPageChange])

  const selectDefaultValue = useMemo(() => {
    if (selectedStatus === 'all') return 'all'
    return selectedStatus ? 1 : 0
  }, [selectedStatus])

  return {
    inputValue,
    searchValue,
    selectedStatus,
    statusList,
    selectDefaultValue,
    handleInputChange,
    onChangeStatus,
    onClearFilter,
    resetPage,
  }
}
