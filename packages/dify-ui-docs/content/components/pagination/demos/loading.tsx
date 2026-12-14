import { Button } from '@langgenius/dify-ui/button'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
  PaginationSkeleton,
} from '@langgenius/dify-ui/pagination'
import * as React from 'react'

const totalLogs = 640
const pageSizeOptions = [10, 25, 50] as const

type PageSize = (typeof pageSizeOptions)[number]

export function PaginationLoadingDemo() {
  const [loading, setLoading] = React.useState(true)
  const [page, setPage] = React.useState(1)
  const [pageSize, setPageSize] = React.useState<PageSize>(25)

  return (
    <div className="flex w-full flex-col items-center gap-4">
      <Button size="small" variant="secondary" onClick={() => setLoading((current) => !current)}>
        {loading ? 'Show loaded bar' : 'Show skeleton'}
      </Button>
      {loading ? (
        <PaginationSkeleton className="px-0 py-0" />
      ) : (
        <Pagination
          aria-label="Workflow logs pagination"
          page={page}
          totalPages={Math.ceil(totalLogs / pageSize)}
          onPageChange={setPage}
          className="px-0 py-0"
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
            <PaginationPageSize
              value={pageSize}
              options={pageSizeOptions}
              onValueChange={(value) => {
                setPageSize(value)
                setPage(1)
              }}
            />
          </PaginationContent>
        </Pagination>
      )}
    </div>
  )
}
