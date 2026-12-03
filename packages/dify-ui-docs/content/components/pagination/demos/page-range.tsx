import {
  PaginationNext,
  PaginationPageList,
  PaginationPrevious,
  PaginationRoot,
} from '@langgenius/dify-ui/pagination'
import * as React from 'react'

export function PaginationPageRangeDemo() {
  const [page, setPage] = React.useState(48)

  return (
    <PaginationRoot
      aria-label="Run history pagination"
      page={page}
      totalPages={120}
      siblingCount={2}
      boundaryCount={2}
      onPageChange={setPage}
      className="w-auto justify-center gap-1 px-0 py-0"
    >
      <PaginationPrevious />
      <PaginationPageList />
      <PaginationNext />
    </PaginationRoot>
  )
}
