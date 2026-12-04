import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@langgenius/dify-ui/pagination'
import * as React from 'react'

const pageSizeOptions = [20, 50, 100] as const

type PageSize = (typeof pageSizeOptions)[number]

export function PaginationLocalizedLabelsDemo() {
  const [page, setPage] = React.useState(3)
  const [pageSize, setPageSize] = React.useState<PageSize>(20)

  return (
    <Pagination
      lang="zh-Hans"
      aria-label="应用列表分页"
      page={page}
      totalPages={Math.ceil(386 / pageSize)}
      onPageChange={setPage}
      labels={{
        previous: '上一页',
        next: '下一页',
        editPageNumber: (current, total) => `第 ${current}/${total} 页：编辑页码`,
        pageNumberInput: '页码',
        perPage: '每页条数',
        goToPage: (page) => `前往第 ${page} 页`,
        currentPage: (page) => `第 ${page} 页，当前页`,
      }}
    >
      <PaginationContent className="max-sm:flex max-sm:flex-wrap max-sm:justify-center">
        <PaginationNavigation>
          <PaginationPrevious />
          <PaginationPageJump />
          <PaginationNext />
        </PaginationNavigation>
        <PaginationPageList className="max-sm:hidden" />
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
  )
}
