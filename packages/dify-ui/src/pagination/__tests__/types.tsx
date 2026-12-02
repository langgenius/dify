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
  PaginationRoot,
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
  expectTypeOf<NonNullable<PaginationProps<PageSize>['pageSize']>['onValueChange']>().toEqualTypeOf<
    (value: PageSize) => void
  >()

  const facadeExplicit = (
    <Pagination<PageSize>
      page={page}
      totalPages={totalPages}
      onPageChange={(nextPage) => {
        expectTypeOf(nextPage).toEqualTypeOf<number>()
      }}
      labels={{
        previous: 'Prev',
        next: 'Next',
        editPageNumber: (currentPage, count) => {
          expectTypeOf(currentPage).toEqualTypeOf<number>()
          expectTypeOf(count).toEqualTypeOf<number>()
          return `${currentPage}/${count}`
        },
      }}
      pageSize={{
        value: 20,
        options: [10, 20, 50],
        ariaLabel: 'Rows per page',
        onValueChange: (nextSize) => {
          expectTypeOf(nextSize).toEqualTypeOf<PageSize>()
        },
      }}
    />
  )

  const facadeInferred = (
    <Pagination
      page={page}
      totalPages={totalPages}
      onPageChange={onPageChange}
      pageSize={{
        value: 10,
        options: pageSizeOptions,
        onValueChange: (nextSize) => {
          expectTypeOf(nextSize).toEqualTypeOf<PageSize>()
          onPageSizeChange(nextSize)
        },
      }}
    />
  )

  const compound = (
    <PaginationRoot
      page={page}
      totalPages={totalPages}
      siblingCount={1}
      boundaryCount={1}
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
    </PaginationRoot>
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

  return {
    facadeExplicit,
    facadeInferred,
    compound,
    standalonePageSize,
    inlineOptionsInferredPageSize,
    skeleton,
  }
}

export function paginationInvalidTypeContract(page: number, totalPages: number) {
  // @ts-expect-error Pagination page size generic is constrained to number.
  type InvalidFacadeGeneric = PaginationProps<string>

  // @ts-expect-error PaginationPageSize generic is constrained to number.
  type InvalidPageSizeGeneric = PaginationPageSizeProps<string>

  const invalidFacadeComponentGeneric = (
    // @ts-expect-error Pagination page size generic is constrained to number.
    <Pagination<string> page={page} totalPages={totalPages} onPageChange={() => {}} />
  )

  const invalidPageSizeComponentGeneric = (
    // @ts-expect-error PaginationPageSize generic is constrained to number.
    <PaginationPageSize<string> value="10" options={['10']} onValueChange={() => {}} />
  )

  // @ts-expect-error Pagination requires onPageChange.
  const missingOnPageChange = <Pagination page={page} totalPages={totalPages} />

  // @ts-expect-error PaginationRoot requires onPageChange.
  const missingRootOnPageChange = <PaginationRoot page={page} totalPages={totalPages} />

  // @ts-expect-error Pagination requires page.
  const missingPage = <Pagination totalPages={totalPages} onPageChange={() => {}} />

  // @ts-expect-error Pagination requires totalPages.
  const missingTotalPages = <Pagination page={page} onPageChange={() => {}} />

  const facadeWithChildren = (
    // @ts-expect-error Pagination facade owns its layout and omits children.
    <Pagination page={page} totalPages={totalPages} onPageChange={() => {}}>
      custom
    </Pagination>
  )

  const rootWithNativeOnChange = (
    <PaginationRoot
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      // @ts-expect-error PaginationRoot omits native nav onChange in favor of onPageChange.
      onChange={() => {}}
    />
  )

  const invalidFacadePageSizeValue = (
    <Pagination<PageSize>
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      pageSize={{
        // @ts-expect-error PageSize value 25 is outside 10 | 20 | 50.
        value: 25,
        options: [10, 20, 50],
        onValueChange: () => {},
      }}
    />
  )

  const invalidFacadePageSizeOptions = (
    <Pagination<PageSize>
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      pageSize={{
        value: 10,
        // @ts-expect-error Option 25 is outside 10 | 20 | 50.
        options: [10, 25, 50],
        onValueChange: () => {},
      }}
    />
  )

  const invalidFacadePageSizeCallback = (
    <Pagination<PageSize>
      page={page}
      totalPages={totalPages}
      onPageChange={() => {}}
      pageSize={{
        value: 10,
        options: [10, 20, 50],
        // @ts-expect-error onValueChange cannot narrow 10 | 20 | 50 to a single literal.
        onValueChange: (nextSize: 10) => void nextSize,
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
      onValueChange={(nextSize: 10) => void nextSize}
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
    invalidFacadeGeneric: null as InvalidFacadeGeneric | null,
    invalidPageSizeGeneric: null as InvalidPageSizeGeneric | null,
    invalidFacadeComponentGeneric,
    invalidPageSizeComponentGeneric,
    missingOnPageChange,
    missingRootOnPageChange,
    missingPage,
    missingTotalPages,
    facadeWithChildren,
    rootWithNativeOnChange,
    invalidFacadePageSizeValue,
    invalidFacadePageSizeOptions,
    invalidFacadePageSizeCallback,
    invalidPageSizeValue,
    invalidPageSizeOption,
    narrowedPageSizeCallback,
    wrongAriaPropOnPageSize,
    missingPagePropOnButton,
  }
}
