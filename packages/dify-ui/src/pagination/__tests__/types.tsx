import type { PaginationPageSizeProps, PaginationProps } from '@langgenius/dify-ui/pagination'
import {
  Pagination,
  PaginationContent,
  PaginationEllipsis,
  PaginationNavigation,
  PaginationNext,
  PaginationPage,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
  PaginationSkeleton,
} from '@langgenius/dify-ui/pagination'
import { expectTypeOf } from 'vite-plus/test'

const pageSizeOptions = [10, 20, 50] as const
type PageSize = (typeof pageSizeOptions)[number]

export function paginationGenericAndControlledTypeContract(
  page: number,
  totalPages: number,
  pageSize: PageSize,
  onPageChange: (nextPage: number) => void,
  onPageSizeChange: (nextSize: PageSize) => void,
) {
  expectTypeOf<PaginationPageSizeProps<PageSize>['value']>().toEqualTypeOf<PageSize>()
  expectTypeOf<PaginationPageSizeProps<PageSize>['options']>().toEqualTypeOf<readonly PageSize[]>()
  expectTypeOf<PaginationProps['onPageChange']>().toEqualTypeOf<(page: number) => void>()

  const compound = (
    <Pagination
      page={page}
      totalPages={totalPages}
      siblingCount={1}
      boundaryCount={1}
      labels={{
        previous: 'Prev',
        next: 'Next',
        editPageNumber: (currentPage, count) => {
          expectTypeOf(currentPage).toEqualTypeOf<number>()
          expectTypeOf(count).toEqualTypeOf<number>()
          return `${currentPage}/${count}`
        },
        pageNumberInput: 'Page number',
        perPage: 'Rows per page',
        goToPage: (targetPage) => {
          expectTypeOf(targetPage).toEqualTypeOf<number>()
          return `Go to ${targetPage}`
        },
        currentPage: (targetPage) => {
          expectTypeOf(targetPage).toEqualTypeOf<number>()
          return `Current ${targetPage}`
        },
      }}
      onPageChange={(nextPage) => {
        expectTypeOf(nextPage).toEqualTypeOf<number>()
        onPageChange(nextPage)
      }}
    >
      <PaginationContent>
        <PaginationNavigation>
          <PaginationPrevious />
          <PaginationPageJump />
          <PaginationNext />
        </PaginationNavigation>
        <PaginationPageList />
        <PaginationPage page={1} />
        <PaginationEllipsis />
        <PaginationPageSize
          value={pageSize}
          options={pageSizeOptions}
          aria-label="Items per page"
          onValueChange={(nextSize) => {
            expectTypeOf(nextSize).toEqualTypeOf<PageSize>()
            onPageSizeChange(nextSize)
          }}
        />
      </PaginationContent>
    </Pagination>
  )

  const standalonePageSize = (
    <PaginationPageSize<PageSize>
      value={10}
      options={[10, 20, 50]}
      onValueChange={(nextSize) => {
        expectTypeOf(nextSize).toEqualTypeOf<PageSize>()
      }}
    />
  )

  const inlineOptionsInferredPageSize = (
    <PaginationPageSize
      value={10}
      options={[10, 20, 50]}
      onValueChange={(nextSize) => {
        expectTypeOf(nextSize).toEqualTypeOf<PageSize>()
      }}
    />
  )

  const skeleton = <PaginationSkeleton />
  // @ts-expect-error PaginationSkeleton is a placeholder and does not hold content.
  const skeletonWithChildren = <PaginationSkeleton>Loading</PaginationSkeleton>

  return {
    compound,
    standalonePageSize,
    inlineOptionsInferredPageSize,
    skeleton,
    skeletonWithChildren,
  }
}

export function paginationInvalidTypeContract(page: number, totalPages: number) {
  // @ts-expect-error PaginationPageSize generic is constrained to number.
  type InvalidPageSizeGeneric = PaginationPageSizeProps<string>

  const invalidPageSizeComponentGeneric = (
    // @ts-expect-error PaginationPageSize generic is constrained to number.
    <PaginationPageSize<string> value="10" options={['10']} onValueChange={() => {}} />
  )

  // @ts-expect-error Pagination requires onPageChange.
  const missingOnPageChange = <Pagination page={page} totalPages={totalPages} />

  // @ts-expect-error Pagination requires page.
  const missingPage = <Pagination totalPages={totalPages} onPageChange={() => {}} />

  // @ts-expect-error Pagination requires totalPages.
  const missingTotalPages = <Pagination page={page} onPageChange={() => {}} />

  const paginationWithNativeOnChange = (
    <Pagination
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      // @ts-expect-error Pagination omits native nav onChange in favor of onPageChange.
      onChange={() => {}}
    />
  )

  const paginationWithLegacyPageSizeProp = (
    <Pagination
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      // @ts-expect-error Pagination is pure compound and does not accept a pageSize config prop.
      pageSize={{
        value: 10,
        options: [10, 20, 50],
        onValueChange: () => {},
      }}
    />
  )

  const invalidPageSizeValue = (
    <PaginationPageSize<PageSize>
      // @ts-expect-error Value 25 is outside 10 | 20 | 50.
      value={25}
      options={[10, 20, 50]}
      onValueChange={() => {}}
    />
  )

  const invalidPageSizeOption = (
    <PaginationPageSize<PageSize>
      value={10}
      // @ts-expect-error Option 25 is outside 10 | 20 | 50.
      options={[10, 25, 50]}
      onValueChange={() => {}}
    />
  )

  const narrowedPageSizeCallback = (
    <PaginationPageSize<PageSize>
      value={10}
      options={[10, 20, 50]}
      // @ts-expect-error onValueChange cannot narrow 10 | 20 | 50 to a single literal.
      onValueChange={(_nextSize: 10) => {}}
    />
  )

  const wrongAriaPropOnPageSize = (
    <PaginationPageSize<PageSize>
      value={10}
      options={[10, 20, 50]}
      onValueChange={() => {}}
      // @ts-expect-error PaginationPageSize uses aria-label instead of ariaLabel.
      ariaLabel="Rows"
    />
  )

  // @ts-expect-error PaginationPage requires a numeric page prop.
  const missingPagePropOnButton = <PaginationPage />

  return {
    invalidPageSizeGeneric: null as InvalidPageSizeGeneric | null,
    invalidPageSizeComponentGeneric,
    missingOnPageChange,
    missingPage,
    missingTotalPages,
    paginationWithNativeOnChange,
    paginationWithLegacyPageSizeProp,
    invalidPageSizeValue,
    invalidPageSizeOption,
    narrowedPageSizeCallback,
    wrongAriaPropOnPageSize,
    missingPagePropOnButton,
  }
}
