import { Pagination } from '@langgenius/dify-ui/pagination'
import * as React from 'react'

const totalDocuments = 1284
const pageSizeOptions = [10, 25, 50] as const

type PageSize = (typeof pageSizeOptions)[number]

export function PaginationHeroDemo() {
  const [page, setPage] = React.useState(1)
  const [pageSize, setPageSize] = React.useState<PageSize>(25)

  return (
    <Pagination
      aria-label="Documents pagination"
      page={page}
      totalPages={Math.ceil(totalDocuments / pageSize)}
      onPageChange={setPage}
      pageSize={{
        value: pageSize,
        options: pageSizeOptions,
        onValueChange: (value) => {
          setPageSize(value)
          setPage(1)
        },
      }}
    />
  )
}
