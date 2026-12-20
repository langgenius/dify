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

const totalApps = 386
const pageSizeOptions = [20, 50, 100] as const

type PageSize = (typeof pageSizeOptions)[number]

export function PaginationLocalizedLabelsDemo() {
  const [page, setPage] = React.useState(3)
  const [pageSize, setPageSize] = React.useState<PageSize>(20)
  const totalPages = Math.ceil(totalApps / pageSize)
  const start = (page - 1) * pageSize + 1
  const end = Math.min(page * pageSize, totalApps)

  return (
    <div lang="zh-Hans" className="flex w-full flex-col items-center gap-3">
      <p className="system-xs-regular text-text-tertiary tabular-nums">
        应用列表 · 第 {start}–{end} 项，共 {totalApps} 项
      </p>
      <Pagination
        aria-label="应用列表分页"
        page={page}
        totalPages={totalPages}
        onPageChange={setPage}
        className="px-0 py-0"
        labels={{
          previous: '上一页',
          next: '下一页',
          editPageNumber: (current, total) => `第 ${current}/${total} 页：编辑页码`,
          pageNumberInput: '页码',
          perPage: '每页条数',
          goToPage: (target) => `前往第 ${target} 页`,
          currentPage: (target) => `第 ${target} 页，当前页`,
        }}
      >
        <PaginationContent>
          <PaginationNavigation>
            <PaginationPrevious />
            <PaginationPageJump>
              第 {page} / {totalPages} 页
            </PaginationPageJump>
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
    </div>
  )
}
