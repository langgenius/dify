'use client'

import type { PaginationProps } from '@langgenius/dify-ui/pagination'
import { Pagination as BasePagination } from '@langgenius/dify-ui/pagination'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'

export function Pagination({ labels, ...props }: PaginationProps) {
  const { t } = useTranslation(['common'])

  const defaultLabels = useMemo<NonNullable<PaginationProps['labels']>>(
    () => ({
      previous: t(($) => $['pagination.previous']),
      next: t(($) => $['pagination.next']),
      editPageNumber: (page, totalPages) =>
        t(($) => $['pagination.editPageNumber'], { page, totalPages }),
      pageNumberInput: t(($) => $['pagination.pageNumber']),
      perPage: t(($) => $['pagination.perPage']),
    }),
    [t],
  )

  return (
    <BasePagination
      {...props}
      labels={{
        previous: labels?.previous ?? defaultLabels.previous,
        next: labels?.next ?? defaultLabels.next,
        editPageNumber: labels?.editPageNumber ?? defaultLabels.editPageNumber,
        pageNumberInput: labels?.pageNumberInput ?? defaultLabels.pageNumberInput,
        perPage: labels?.perPage ?? defaultLabels.perPage,
        goToPage: labels?.goToPage,
        currentPage: labels?.currentPage,
      }}
    />
  )
}

/* oxlint-disable no-barrel-files/no-barrel-files -- Keep this localized pagination and its unchanged parts/types in one component entry. */
export {
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@langgenius/dify-ui/pagination'
/** @public */
export {
  PaginationEllipsis,
  PaginationPage,
  PaginationSkeleton,
} from '@langgenius/dify-ui/pagination'
/** @public */
export type {
  PaginationContentProps,
  PaginationEllipsisProps,
  PaginationNavigationProps,
  PaginationNextProps,
  PaginationPageJumpProps,
  PaginationPageListProps,
  PaginationPageProps,
  PaginationPageSizeProps,
  PaginationPreviousProps,
  PaginationProps,
  PaginationSkeletonProps,
} from '@langgenius/dify-ui/pagination'
/* oxlint-enable no-barrel-files/no-barrel-files */
