'use client'

import { Button as BaseButton } from '@base-ui/react/button'
import * as React from 'react'
import { cn } from '../cn'
import { iconButtonVariants } from '../icon-button'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'
import { mergeProps } from '../merge-props'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '../number-field'
import { SegmentedControl, SegmentedControlItem } from '../segmented-control'
import { useMergedRefs } from '../use-merged-refs'
import { useRender } from '../use-render'

type PageItem = number | 'ellipsis-start' | 'ellipsis-end'

type PaginationContextValue = {
  page: number
  totalPages: number
  hasPages: boolean
  onPageChange: (page: number) => void
  items: PageItem[]
}

const PaginationContext = React.createContext<PaginationContextValue | null>(null)

function usePaginationContext(component: string) {
  const context = React.useContext(PaginationContext)

  if (!context) throw new Error(`${component} must be used inside PaginationRoot.`)

  return context
}

function clampPage(page: number, totalPages: number) {
  if (!Number.isFinite(page)) return 1

  return Math.min(Math.max(Math.trunc(page), 1), Math.max(totalPages, 1))
}

function normalizeTotalPages(totalPages: number) {
  if (!Number.isFinite(totalPages)) return 0

  return Math.max(Math.trunc(totalPages), 0)
}

function range(start: number, end: number) {
  if (end < start) return []

  return Array.from({ length: end - start + 1 }, (_, index) => start + index)
}

type GetPageItemsOptions = {
  page: number
  totalPages: number
  siblingCount: number
  boundaryCount: number
}

function getPageItems({
  page,
  totalPages,
  siblingCount,
  boundaryCount,
}: GetPageItemsOptions): PageItem[] {
  if (totalPages <= 0) return []

  const normalizedPage = clampPage(page, totalPages)
  const normalizedBoundaryCount = Number.isFinite(boundaryCount)
    ? Math.max(Math.trunc(boundaryCount), 0)
    : 1
  const normalizedSiblingCount = Number.isFinite(siblingCount)
    ? Math.max(Math.trunc(siblingCount), 0)
    : 1
  const visibleItemCount = normalizedBoundaryCount * 2 + normalizedSiblingCount * 2 + 3

  if (totalPages <= visibleItemCount) return range(1, totalPages)

  const startPages = range(1, Math.min(normalizedBoundaryCount, totalPages))
  const endPages = range(
    Math.max(totalPages - normalizedBoundaryCount + 1, normalizedBoundaryCount + 1),
    totalPages,
  )
  const firstEndPage = endPages.at(0)
  const siblingStart = Math.max(
    Math.min(
      normalizedPage - normalizedSiblingCount,
      totalPages - normalizedBoundaryCount - normalizedSiblingCount * 2 - 1,
    ),
    normalizedBoundaryCount + 2,
  )
  const siblingEnd = Math.min(
    Math.max(
      normalizedPage + normalizedSiblingCount,
      normalizedBoundaryCount + normalizedSiblingCount * 2 + 2,
    ),
    firstEndPage !== undefined ? firstEndPage - 2 : totalPages - 1,
  )
  const items: PageItem[] = [...startPages]

  if (siblingStart > normalizedBoundaryCount + 2) items.push('ellipsis-start')
  else if (normalizedBoundaryCount + 1 < totalPages - normalizedBoundaryCount)
    items.push(normalizedBoundaryCount + 1)

  items.push(...range(siblingStart, siblingEnd))

  if (siblingEnd < totalPages - normalizedBoundaryCount - 1) items.push('ellipsis-end')
  else if (totalPages - normalizedBoundaryCount > normalizedBoundaryCount)
    items.push(totalPages - normalizedBoundaryCount)

  items.push(...endPages)
  return items
}

type PaginationRootProps = Omit<useRender.ComponentProps<'nav'>, 'onChange'> & {
  /**
   * The current page, starting at 1.
   * Values outside `1` to `totalPages` are clamped.
   */
  page: number
  /**
   * The total number of pages.
   * When it is 0 or less, the page controls render nothing.
   */
  totalPages: number
  /**
   * Callback fired when the user navigates to a different page.
   * Receives the clamped target page and is not called when the page does not change.
   */
  onPageChange: (page: number) => void
  /**
   * The number of pages shown on each side of the current page before an ellipsis.
   * @default 1
   */
  siblingCount?: number
  /**
   * The number of pages always shown at the start and end of the page list.
   * @default 1
   */
  boundaryCount?: number
}

/**
 * Provides pagination state and page-range computation for custom pagination layouts.
 * Renders a `<nav>` element.
 */
function PaginationRoot({
  page,
  totalPages,
  onPageChange,
  siblingCount = 1,
  boundaryCount = 1,
  render,
  children,
  className,
  ...props
}: PaginationRootProps) {
  const normalizedTotalPages = normalizeTotalPages(totalPages)
  const normalizedPage = clampPage(page, normalizedTotalPages)
  const hasPages = normalizedTotalPages > 0
  const items = React.useMemo(
    () =>
      getPageItems({
        page: normalizedPage,
        totalPages: normalizedTotalPages,
        siblingCount,
        boundaryCount,
      }),
    [boundaryCount, normalizedPage, normalizedTotalPages, siblingCount],
  )

  const context = React.useMemo<PaginationContextValue>(
    () => ({
      page: normalizedPage,
      totalPages: normalizedTotalPages,
      hasPages,
      onPageChange: (nextPage) => {
        const normalizedNextPage = clampPage(nextPage, normalizedTotalPages)

        if (normalizedNextPage !== normalizedPage) onPageChange(normalizedNextPage)
      },
      items,
    }),
    [hasPages, items, normalizedPage, normalizedTotalPages, onPageChange],
  )

  const defaultProps: useRender.ElementProps<'nav'> = {
    'aria-label': 'Pagination',
    className: cn(
      'flex w-full min-w-0 items-center justify-between px-6 py-3 select-none',
      className,
    ),
    children: <PaginationContext.Provider value={context}>{children}</PaginationContext.Provider>,
  }

  return useRender({
    defaultTagName: 'nav',
    render,
    props: mergeProps<'nav'>(defaultProps, props),
  })
}

type PaginationNavigationProps = useRender.ComponentProps<'div'>

type PaginationContentProps = useRender.ComponentProps<'div'>

function PaginationContent({ render, className, ...props }: PaginationContentProps) {
  const defaultProps: useRender.ElementProps<'div'> = {
    className: cn(
      'grid w-full min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2',
      className,
    ),
  }

  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(defaultProps, props),
  })
}

function PaginationNavigation({ render, className, ...props }: PaginationNavigationProps) {
  const defaultProps: useRender.ElementProps<'div'> = {
    className: cn(
      'flex shrink-0 items-center gap-0.5 justify-self-start rounded-[10px] bg-background-section-burn p-0.5',
      className,
    ),
  }

  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(defaultProps, props),
  })
}

type PaginationPreviousProps = Omit<BaseButton.Props, 'children'> & {
  /**
   * The button content. Renders a left arrow icon when omitted.
   */
  children?: React.ReactNode
}

type PaginationNextProps = Omit<BaseButton.Props, 'children'> & {
  /**
   * The button content. Renders a right arrow icon when omitted.
   */
  children?: React.ReactNode
}

const paginationArrowButtonClassName = cn(
  iconButtonVariants({ variant: 'secondary', size: 'lg' }),
  'size-7 shrink-0 touch-manipulation',
)

function PaginationPrevious({
  className,
  children,
  'aria-label': ariaLabel,
  ...props
}: PaginationPreviousProps) {
  const pagination = usePaginationContext('PaginationPrevious')

  if (!pagination.hasPages) return null

  const disabled = props.disabled || pagination.page <= 1

  return (
    <BaseButton
      {...props}
      type="button"
      aria-label={ariaLabel ?? 'Previous page'}
      className={(state) => cn(paginationArrowButtonClassName, resolveClassName(className, state))}
      disabled={disabled}
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !disabled) pagination.onPageChange(pagination.page - 1)
      }}
    >
      {children ?? (
        <span
          className="i-ri-arrow-left-line size-4 [&:dir(rtl)]:-scale-x-100"
          aria-hidden="true"
        />
      )}
    </BaseButton>
  )
}

function PaginationNext({
  className,
  children,
  'aria-label': ariaLabel,
  ...props
}: PaginationNextProps) {
  const pagination = usePaginationContext('PaginationNext')

  if (!pagination.hasPages) return null

  const disabled = props.disabled || pagination.page >= pagination.totalPages

  return (
    <BaseButton
      {...props}
      type="button"
      aria-label={ariaLabel ?? 'Next page'}
      className={(state) => cn(paginationArrowButtonClassName, resolveClassName(className, state))}
      disabled={disabled}
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !disabled) pagination.onPageChange(pagination.page + 1)
      }}
    >
      {children ?? (
        <span
          className="i-ri-arrow-right-line size-4 [&:dir(rtl)]:-scale-x-100"
          aria-hidden="true"
        />
      )}
    </BaseButton>
  )
}

type PaginationPageJumpProps = Omit<BaseButton.Props, 'children'> & {
  /**
   * The accessible name of the page number input shown while editing.
   * @default 'Page number'
   */
  inputLabel?: string
  /**
   * The button content. Renders the current page and the total pages when omitted.
   */
  children?: React.ReactNode
}

function PaginationPageJump({
  className,
  ref,
  inputLabel = 'Page number',
  children,
  'aria-label': ariaLabel,
  ...props
}: PaginationPageJumpProps) {
  const pagination = usePaginationContext('PaginationPageJump')
  const [editing, setEditing] = React.useState(false)
  const summaryButtonRef = React.useRef<HTMLButtonElement | null>(null)
  const restoreSummaryFocusRef = React.useRef(false)
  const mergedSummaryRef = useMergedRefs(summaryButtonRef, ref)

  React.useLayoutEffect(() => {
    if (editing || !restoreSummaryFocusRef.current) return

    restoreSummaryFocusRef.current = false

    const summaryButton = summaryButtonRef.current
    if (!summaryButton) return

    const activeElement = summaryButton.ownerDocument.activeElement
    if (activeElement && activeElement !== summaryButton.ownerDocument.body) return

    summaryButton.focus({ preventScroll: true })
  }, [editing])

  if (!pagination.hasPages) return null

  if (editing) {
    return (
      <span
        data-page-summary={`${pagination.page}/${pagination.totalPages}`}
        className="inline-grid h-7 system-xs-medium tabular-nums after:invisible after:col-start-1 after:row-start-1 after:py-1.5 after:ps-2 after:pe-3 after:content-[attr(data-page-summary)]"
      >
        <NumberField
          key={pagination.page}
          className="col-start-1 row-start-1 w-full"
          defaultValue={pagination.page}
          min={1}
          max={Math.max(pagination.totalPages, 1)}
          onValueCommitted={(value) => {
            if (value !== null) pagination.onPageChange(value)

            setEditing(false)
          }}
        >
          <NumberFieldGroup className="h-7 w-full min-w-0 rounded-lg border-[0.5px] border-components-input-border-active bg-components-input-bg-active shadow-xs">
            <NumberFieldInput
              aria-label={inputLabel}
              // oxlint-disable-next-line jsx-a11y/no-autofocus -- Editing starts after an explicit user action and focus must move to the replacement input.
              autoFocus
              className="px-2 py-1.5 text-center system-xs-medium tabular-nums"
              onBlur={() => setEditing(false)}
              onFocus={(event) => event.currentTarget.select()}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  restoreSummaryFocusRef.current = true
                  event.currentTarget.blur()
                  return
                }

                if (event.key === 'Escape') {
                  event.preventDefault()
                  restoreSummaryFocusRef.current = true
                  setEditing(false)
                }
              }}
            />
          </NumberFieldGroup>
        </NumberField>
      </span>
    )
  }

  return (
    <BaseButton
      {...props}
      ref={mergedSummaryRef}
      type="button"
      aria-label={ariaLabel ?? `${pagination.page}/${pagination.totalPages}: Edit page number`}
      className={(state) =>
        cn(
          'inline-flex h-7 touch-manipulation items-center justify-center gap-0.5 rounded-lg px-2 py-1.5 system-xs-medium text-text-secondary tabular-nums hover:cursor-text hover:bg-state-base-hover-alt',
          focusRingClassName,
          resolveClassName(className, state),
        )
      }
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented) setEditing(true)
      }}
    >
      {children ?? (
        <React.Fragment>
          <span>{pagination.page}</span>
          <span className="text-text-quaternary">/</span>
          <span>{pagination.totalPages}</span>
        </React.Fragment>
      )}
    </BaseButton>
  )
}

type PaginationPageListProps = useRender.ComponentProps<'ol'>

function PaginationPageList({ render, className, ...props }: PaginationPageListProps) {
  const pagination = usePaginationContext('PaginationPageList')

  const defaultProps: useRender.ElementProps<'ol'> = {
    className: cn(
      'col-start-2 flex min-w-0 list-none items-center gap-0.5 justify-self-center',
      className,
    ),
    children: pagination.items.map((item) => (
      <li key={item}>
        {typeof item === 'number' ? <PaginationPage page={item} /> : <PaginationEllipsis />}
      </li>
    )),
  }

  return useRender({
    defaultTagName: 'ol',
    render,
    props: mergeProps<'ol'>(defaultProps, props),
    enabled: pagination.hasPages,
  })
}

type PaginationPageProps = Omit<BaseButton.Props, 'children'> & {
  /**
   * The page this button navigates to.
   * Marked with `aria-current="page"` when it is the current page.
   */
  page: number
  /**
   * The button content. Renders the page number when omitted.
   */
  children?: React.ReactNode
}

function PaginationPage({
  page,
  className,
  children,
  'aria-label': ariaLabel,
  ...props
}: PaginationPageProps) {
  const pagination = usePaginationContext('PaginationPage')
  const current = page === pagination.page

  return (
    <BaseButton
      {...props}
      type="button"
      aria-current={current ? 'page' : undefined}
      aria-label={ariaLabel ?? (current ? `Page ${page}, current page` : `Go to page ${page}`)}
      className={(state) =>
        cn(
          'inline-flex h-8 min-w-8 touch-manipulation items-center justify-center rounded-lg px-1 py-2 system-sm-medium text-text-tertiary tabular-nums hover:bg-components-button-ghost-bg-hover hover:text-text-secondary',
          focusRingClassName,
          current &&
            'bg-components-button-tertiary-bg text-components-button-tertiary-text hover:bg-components-button-ghost-bg-hover',
          resolveClassName(className, state),
        )
      }
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented) pagination.onPageChange(page)
      }}
    >
      {children ?? page}
    </BaseButton>
  )
}

type PaginationEllipsisProps = useRender.ComponentProps<'span'>

function PaginationEllipsis({ render, className, ...props }: PaginationEllipsisProps) {
  const defaultProps: useRender.ElementProps<'span'> = {
    'aria-hidden': true,
    className: cn(
      'flex size-8 items-center justify-center px-1 py-2 system-sm-medium text-text-tertiary',
      className,
    ),
    children: '…',
  }

  return useRender({
    defaultTagName: 'span',
    render,
    props: mergeProps<'span'>(defaultProps, props),
  })
}

type PaginationPageSizeProps<Value extends number = number> = {
  /**
   * The selected page size.
   */
  value: Value
  /**
   * The page sizes to choose from.
   */
  options: readonly Value[]
  /**
   * Callback fired when a different page size is selected.
   */
  onValueChange: (value: Value) => void
  /**
   * The visible label shown while the selector is hovered or focused.
   * @default 'Items per page'
   */
  label?: React.ReactNode
  /**
   * The accessible name of the page size options.
   * @default 'Items per page'
   */
  'aria-label'?: string
  /**
   * CSS class applied to the container element.
   */
  className?: string
}

function PaginationPageSize<Value extends number = number>({
  value,
  options,
  onValueChange,
  label = 'Items per page',
  'aria-label': ariaLabel = 'Items per page',
  className,
}: PaginationPageSizeProps<Value>) {
  return (
    <div
      className={cn(
        'group/page-size col-start-3 flex shrink-0 items-center justify-end gap-2 justify-self-end',
        className,
      )}
    >
      <div className="w-13 shrink-0 text-end system-2xs-regular-uppercase text-text-tertiary opacity-0 transition-opacity group-focus-within/page-size:opacity-100 group-hover/page-size:opacity-100 motion-reduce:transition-none">
        {label}
      </div>
      <SegmentedControl
        value={value}
        aria-label={ariaLabel}
        onValueChange={(value) => onValueChange(value)}
      >
        {options.map((option) => (
          <SegmentedControlItem<Value>
            key={option}
            value={option}
            className="min-w-9 data-checked:text-text-primary"
          >
            {option}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>
    </div>
  )
}

type PaginationLabels = {
  /**
   * The accessible name of the previous page button.
   * @default 'Previous page'
   */
  previous?: string
  /**
   * The accessible name of the next page button.
   * @default 'Next page'
   */
  next?: string
  /**
   * Returns the accessible name of the page summary button that starts page number editing.
   */
  editPageNumber?: (page: number, totalPages: number) => string
  /**
   * The accessible name of the page number input.
   * @default 'Page number'
   */
  pageNumberInput?: string
}

type PaginationPageSizeConfig<Value extends number = number> = Pick<
  PaginationPageSizeProps<Value>,
  'value' | 'options' | 'onValueChange' | 'label'
> & {
  /**
   * The accessible name of the page size options.
   * @default 'Items per page'
   */
  ariaLabel?: string
}

type PaginationProps<Value extends number = number> = Omit<PaginationRootProps, 'children'> & {
  /**
   * Accessible names for the built-in controls, usually translated strings.
   */
  labels?: PaginationLabels
  /**
   * Renders a page size selector when provided.
   */
  pageSize?: PaginationPageSizeConfig<Value>
}

/**
 * A pre-assembled pagination bar with page buttons, an inline page-jump input, and an optional
 * page-size selector.
 * Renders a `<nav>` element, or `null` when `totalPages <= 0`.
 *
 * Compose `PaginationRoot` and its sub-parts directly when you need a custom layout.
 */
function Pagination<Value extends number = number>({
  labels,
  pageSize,
  page,
  totalPages,
  onPageChange,
  ...props
}: PaginationProps<Value>) {
  const normalizedTotalPages = normalizeTotalPages(totalPages)
  const normalizedPage = clampPage(page, normalizedTotalPages)
  const editPageNumber = labels?.editPageNumber?.(normalizedPage, normalizedTotalPages)

  if (normalizedTotalPages <= 0) return null

  return (
    <PaginationRoot page={page} totalPages={totalPages} onPageChange={onPageChange} {...props}>
      <PaginationContent>
        <PaginationNavigation>
          <PaginationPrevious aria-label={labels?.previous} />
          <PaginationPageJump aria-label={editPageNumber} inputLabel={labels?.pageNumberInput} />
          <PaginationNext aria-label={labels?.next} />
        </PaginationNavigation>
        <PaginationPageList />
        {pageSize && (
          <PaginationPageSize
            value={pageSize.value}
            options={pageSize.options}
            onValueChange={pageSize.onValueChange}
            label={pageSize.label}
            aria-label={pageSize.ariaLabel}
          />
        )}
      </PaginationContent>
    </PaginationRoot>
  )
}

type PaginationSkeletonProps = useRender.ComponentProps<'div'>

function PaginationSkeleton({ render, className, ...props }: PaginationSkeletonProps) {
  const defaultProps: useRender.ElementProps<'div'> = {
    'aria-hidden': true,
    className: cn(
      'flex w-full min-w-0 items-center justify-between px-6 py-3 select-none',
      className,
    ),
    children: (
      <div className="grid w-full min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
        <div className="flex shrink-0 items-center gap-0.5 justify-self-start rounded-[10px] bg-background-section-burn p-0.5">
          <div className="size-7 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
          <div className="h-7 min-w-14 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
          <div className="size-7 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
        </div>
        <div className="col-start-2 flex items-center gap-0.5 justify-self-center">
          {range(1, 8).map((item) => (
            <div
              key={item}
              className="h-8 min-w-8 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none"
            />
          ))}
        </div>
        <div className="col-start-3 flex shrink-0 items-center justify-self-end">
          <div className="h-8 w-28 animate-pulse rounded-[10px] bg-state-base-hover motion-reduce:animate-none" />
        </div>
      </div>
    ),
  }

  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(defaultProps, props),
  })
}

export {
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
}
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
  PaginationRootProps,
  PaginationSkeletonProps,
}
