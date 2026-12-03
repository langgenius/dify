import {
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPrevious,
  PaginationRoot,
} from '@langgenius/dify-ui/pagination'
import * as React from 'react'

export function PaginationCompactDemo() {
  const [page, setPage] = React.useState(1)

  return (
    <PaginationRoot
      aria-label="Segments pagination"
      page={page}
      totalPages={18}
      onPageChange={setPage}
      className="w-auto justify-center px-0 py-0"
    >
      <PaginationNavigation>
        <PaginationPrevious />
        <PaginationPageJump />
        <PaginationNext />
      </PaginationNavigation>
    </PaginationRoot>
  )
}
