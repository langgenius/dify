import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import { APP_PAGE_LIMIT } from '@/config'

type LogPaginationProps = {
  page: number
  limit: number
  total?: number
  onPageChange: (page: number) => void
  onLimitChange: (limit: number) => void
}

export function LogPagination({
  page,
  limit,
  total = 0,
  onPageChange,
  onLimitChange,
}: LogPaginationProps) {
  // Keep the size selector available when a larger page size fits all results.
  if (total <= APP_PAGE_LIMIT) return null

  return (
    <Pagination
      page={page}
      totalPages={Math.ceil(total / limit)}
      onPageChange={onPageChange}
      className="min-h-14 shrink-0 px-0"
    >
      <PaginationContent>
        <PaginationNavigation>
          <PaginationPrevious />
          <PaginationPageJump />
          <PaginationNext />
        </PaginationNavigation>
        <PaginationPageList className="@max-2xl:hidden" />
        <PaginationPageSize
          value={limit}
          options={[APP_PAGE_LIMIT, 25, 50]}
          onValueChange={(nextLimit) => {
            onPageChange(1)
            onLimitChange(nextLimit)
          }}
        />
      </PaginationContent>
    </Pagination>
  )
}
