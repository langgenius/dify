import type { ReactNode } from 'react'
import SearchBox from './search-box'
import TagFilter from './tag-filter'

export type FilterState = {
  tags: string[]
  searchQuery: string
}

type FilterManagementProps = {
  filters: FilterState
  hideTagFilter?: boolean
  onFiltersChange: (filters: FilterState) => void
  rightSlot?: ReactNode
}

const FilterManagement = ({
  filters,
  hideTagFilter,
  onFiltersChange,
  rightSlot,
}: FilterManagementProps) => {
  const showRightSlot = rightSlot !== undefined && rightSlot !== null

  return (
    <div className="flex w-full items-center gap-2 self-stretch">
      {!hideTagFilter && (
        <TagFilter
          value={filters.tags}
          onChange={(tags) => onFiltersChange({ ...filters, tags })}
        />
      )}
      <SearchBox
        searchQuery={filters.searchQuery}
        onChange={(searchQuery) => onFiltersChange({ ...filters, searchQuery })}
      />
      {showRightSlot && <div className="ms-auto shrink-0">{rightSlot}</div>}
    </div>
  )
}

export default FilterManagement
