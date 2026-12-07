'use client'

import { Button as BaseButton } from '@base-ui/react/button'
import { formatNumber } from '@base-ui/utils/formatNumber'
import { ownerDocument } from '@base-ui/utils/owner'
import { activeElement } from '@base-ui/utils/shadowDom'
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

type PaginationLabels = {
  /**
   * The accessible name of the previous page button.
   * @default 'Previous page'
   */
  previous: string
  /**
   * The accessible name of the next page button.
   * @default 'Next page'
   */
  next: string
  /**
   * Returns the accessible name of the page summary button that starts page number editing.
   * @default (page, totalPages) => `${page}/${totalPages}: Edit page number`
   */
  editPageNumber: (page: number, totalPages: number) => string
  /**
   * The accessible name of the page number input shown while editing.
   * @default 'Page number'
   */
  pageNumberInput: string
  /**
   * The visible and accessible label of the page size selector.
   * @default 'Items per page'
   */
  perPage: string
  /**
   * Returns the accessible name of a non-current page button.
   * @default (page) => `Go to page ${page}`
   */
  goToPage: (page: number) => string
  /**
   * Returns the accessible name of the current page button.
   * @default (page) => `Page ${page}, current page`
   */
  currentPage: (page: number) => string
}

const defaultLabels: PaginationLabels = {
  previous: 'Previous page',
  next: 'Next page',
  editPageNumber: (page, totalPages) => `${page}/${totalPages}: Edit page number`,
  pageNumberInput: 'Page number',
  perPage: 'Items per page',
  goToPage: (page) => `Go to page ${page}`,
  currentPage: (page) => `Page ${page}, current page`,
}

type PaginationContextValue = {
  page: number
  totalPages: number
  hasPages: boolean
  onPageChange: (page: number) => void
  items: PageItem[]
  labels: PaginationLabels
}

const PaginationContext = React.createContext<PaginationContextValue | null>(null)

function usePaginationContext(component: string) {
  const context = React.useContext(PaginationContext)

  if (!context) throw new Error(`${component} must be used inside Pagination.`)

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

type PaginationProps = Omit<useRender.ComponentProps<'nav'>, 'onChange'> & {
  /**
   * The current page, starting at 1.
   * Values outside `1` to `totalPages` are clamped.
   */
  page: number
  /**
   * The total number of pages.
   * When it is 0 or less, the pagination bar renders nothing.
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
  /**
   * Accessible names and labels for the built-in controls, usually translated strings.
   * Missing entries fall back to English.
   */
  labels?: Partial<PaginationLabels>
}

/**
 * Provides pagination state, page-range computation, and default control labels for composed
 * pagination layouts.
 * Renders a `<nav>` element, or `null` when `totalPages <= 0`.
 */
function Pagination({
  page,
  totalPages,
  onPageChange,
  siblingCount = 1,
  boundaryCount = 1,
  labels,
  render,
  children,
  className,
  ...props
}: PaginationProps) {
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
  const resolvedLabels = React.useMemo<PaginationLabels>(
    () => ({
      previous: labels?.previous ?? defaultLabels.previous,
      next: labels?.next ?? defaultLabels.next,
      editPageNumber: labels?.editPageNumber ?? defaultLabels.editPageNumber,
      pageNumberInput: labels?.pageNumberInput ?? defaultLabels.pageNumberInput,
      perPage: labels?.perPage ?? defaultLabels.perPage,
      goToPage: labels?.goToPage ?? defaultLabels.goToPage,
      currentPage: labels?.currentPage ?? defaultLabels.currentPage,
    }),
    [
      labels?.currentPage,
      labels?.editPageNumber,
      labels?.goToPage,
      labels?.next,
      labels?.pageNumberInput,
      labels?.perPage,
      labels?.previous,
    ],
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
      labels: resolvedLabels,
    }),
    [hasPages, items, normalizedPage, normalizedTotalPages, onPageChange, resolvedLabels],
  )

  const defaultProps: useRender.ElementProps<'nav'> = {
    'aria-label': 'Pagination',
    className: cn(
      '@container flex w-full min-w-0 items-center justify-between px-6 py-3 select-none',
      className,
    ),
    children: <PaginationContext.Provider value={context}>{children}</PaginationContext.Provider>,
  }

  return useRender({
    defaultTagName: 'nav',
    render,
    props: mergeProps<'nav'>(defaultProps, props),
    enabled: hasPages,
  })
}

type PaginationNavigationProps = useRender.ComponentProps<'div'>

type PaginationContentProps = useRender.ComponentProps<'div'>

/**
 * Lays out the navigation, page list, and page size in three columns, wrapping them in narrow
 * containers.
 * Renders a `<div>` element.
 */
function PaginationContent({ render, className, ...props }: PaginationContentProps) {
  const defaultProps: useRender.ElementProps<'div'> = {
    className: cn(
      'grid w-full min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 @max-2xl:flex @max-2xl:flex-wrap @max-2xl:justify-between',
      className,
    ),
  }

  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(defaultProps, props),
  })
}

/**
 * Groups the previous, page jump, and next controls on a shared surface.
 * Renders a `<div>` element.
 */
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

/**
 * A button that goes to the previous page; disabled on the first page.
 * Renders a `<button>` element.
 */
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
      aria-label={ariaLabel ?? pagination.labels.previous}
      className={(state) => cn(paginationArrowButtonClassName, resolveClassName(className, state))}
      disabled={disabled}
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !disabled) pagination.onPageChange(pagination.page - 1)
      }}
    >
      {children ?? (
        <span
          className="i-dify-ui-ri-arrow-left-line size-4 [&:dir(rtl)]:-scale-x-100"
          aria-hidden="true"
        />
      )}
    </BaseButton>
  )
}

/**
 * A button that goes to the next page; disabled on the last page.
 * Renders a `<button>` element.
 */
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
      aria-label={ariaLabel ?? pagination.labels.next}
      className={(state) => cn(paginationArrowButtonClassName, resolveClassName(className, state))}
      disabled={disabled}
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !disabled) pagination.onPageChange(pagination.page + 1)
      }}
    >
      {children ?? (
        <span
          className="i-dify-ui-ri-arrow-right-line size-4 [&:dir(rtl)]:-scale-x-100"
          aria-hidden="true"
        />
      )}
    </BaseButton>
  )
}

const pageNumberFormat: Intl.NumberFormatOptions = {
  useGrouping: false,
  maximumFractionDigits: 0,
}

type PaginationPageJumpProps = Omit<BaseButton.Props, 'children'> & {
  /**
   * The accessible name of the page number input shown while editing.
   * Defaults to `labels.pageNumberInput` from `Pagination`, or `'Page number'`.
   */
  inputLabel?: string
  /**
   * The button content. Renders the current page and the total pages when omitted.
   */
  children?: React.ReactNode
}

/**
 * A button showing the current and total pages that turns into a number input for jumping to a
 * page. Enter or blur commits the page and Escape cancels.
 * Renders a `<button>` element, or an `<input>` element while editing.
 */
function PaginationPageJump({
  className,
  ref,
  inputLabel,
  children,
  'aria-label': ariaLabel,
  ...props
}: PaginationPageJumpProps) {
  const pagination = usePaginationContext('PaginationPageJump')
  const [editing, setEditing] = React.useState(false)
  const summaryButtonRef = React.useRef<HTMLButtonElement | null>(null)
  const restoreSummaryFocusRef = React.useRef(false)
  const pendingKeyboardValueRef = React.useRef<number | null>(null)
  const settledRef = React.useRef(false)
  const mergedSummaryRef = useMergedRefs(summaryButtonRef, ref)

  if (props.disabled && editing) setEditing(false)

  React.useLayoutEffect(() => {
    pendingKeyboardValueRef.current = null
    settledRef.current = false
  }, [editing, pagination.page])

  React.useLayoutEffect(() => {
    if (editing || !restoreSummaryFocusRef.current) return

    restoreSummaryFocusRef.current = false

    const summaryButton = summaryButtonRef.current
    if (!summaryButton) return

    const doc = ownerDocument(summaryButton)
    const currentActiveElement = activeElement(doc)
    if (currentActiveElement && currentActiveElement !== doc.body) return

    summaryButton.focus({ preventScroll: true })
  }, [editing])

  if (!pagination.hasPages) return null

  const commitPage = (nextPage: number | null) => {
    if (settledRef.current || props.disabled) return

    settledRef.current = true
    pendingKeyboardValueRef.current = null

    if (nextPage !== null) pagination.onPageChange(nextPage)
  }

  if (editing && !props.disabled) {
    return (
      <span
        data-page-summary={`${pagination.page}/${pagination.totalPages}`}
        className="inline-grid h-7 system-xs-medium tabular-nums after:invisible after:col-start-1 after:row-start-1 after:py-1.5 after:ps-2 after:pe-3 after:content-[attr(data-page-summary)]"
      >
        <NumberField
          key={pagination.page}
          className="col-start-1 row-start-1 w-full"
          defaultValue={pagination.page}
          format={pageNumberFormat}
          min={1}
          max={Math.max(pagination.totalPages, 1)}
          smallStep={1}
          onValueChange={(_value, eventDetails) => {
            if (eventDetails.reason !== 'keyboard') pendingKeyboardValueRef.current = null
          }}
          onValueCommitted={(value, eventDetails) => {
            if (settledRef.current || props.disabled) return

            if (eventDetails.reason === 'keyboard') {
              pendingKeyboardValueRef.current = value
              return
            }

            commitPage(value)
            setEditing(false)
          }}
        >
          <NumberFieldGroup className="h-7 border-[0.5px] bg-components-input-bg-active shadow-xs">
            <NumberFieldInput
              aria-label={inputLabel ?? pagination.labels.pageNumberInput}
              // oxlint-disable-next-line jsx-a11y/no-autofocus -- Editing starts after an explicit user action and focus must move to the replacement input.
              autoFocus
              className="px-2 py-1.5 text-center system-xs-medium tabular-nums select-text"
              onBlur={(event) => {
                if (
                  !settledRef.current &&
                  !props.disabled &&
                  pendingKeyboardValueRef.current !== null &&
                  event.currentTarget.value ===
                    formatNumber(pendingKeyboardValueRef.current, undefined, pageNumberFormat)
                ) {
                  commitPage(pendingKeyboardValueRef.current)
                }

                setEditing(false)
              }}
              onFocus={(event) => event.currentTarget.select()}
              onKeyDown={(event) => {
                // oxlint-disable-next-line typescript/no-deprecated -- Safari reports IME composition through keyCode 229 without or after isComposing.
                if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return

                if (event.key === 'Enter') {
                  event.preventDefault()
                  restoreSummaryFocusRef.current = true
                  event.currentTarget.blur()
                  return
                }

                if (event.key === 'Escape') {
                  event.preventDefault()
                  settledRef.current = true
                  pendingKeyboardValueRef.current = null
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
      aria-label={
        ariaLabel ?? pagination.labels.editPageNumber(pagination.page, pagination.totalPages)
      }
      className={(state) =>
        cn(
          'group/page-jump inline-flex h-7 touch-manipulation items-center justify-center gap-0.5 rounded-lg px-2 py-1.5 system-xs-medium text-text-secondary tabular-nums',
          'not-data-disabled:hover:cursor-text not-data-disabled:hover:bg-state-base-hover-alt',
          'data-disabled:cursor-not-allowed data-disabled:text-text-disabled',
          focusRingClassName,
          resolveClassName(className, state),
        )
      }
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !props.disabled) {
          settledRef.current = false
          pendingKeyboardValueRef.current = null
          setEditing(true)
        }
      }}
    >
      {children ?? (
        <React.Fragment>
          <span>{pagination.page}</span>
          <span className="text-text-quaternary group-data-disabled/page-jump:text-text-disabled">
            /
          </span>
          <span>{pagination.totalPages}</span>
        </React.Fragment>
      )}
    </BaseButton>
  )
}

type PaginationPageListProps = useRender.ComponentProps<'ol'>

/**
 * Lists a page button for each page in the computed range, with ellipses for skipped pages.
 * Renders an `<ol>` element.
 */
function PaginationPageList({ render, className, ...props }: PaginationPageListProps) {
  const pagination = usePaginationContext('PaginationPageList')

  const defaultProps: useRender.ElementProps<'ol'> = {
    className: cn(
      'col-start-2 flex min-w-0 list-none items-center gap-0.5 justify-self-center @max-2xl:flex-wrap @max-2xl:justify-center',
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

/**
 * A button that goes to a specific page, marked with `aria-current="page"` when it is the
 * current page.
 * Renders a `<button>` element.
 */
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
      aria-label={
        ariaLabel ??
        (current ? pagination.labels.currentPage(page) : pagination.labels.goToPage(page))
      }
      className={(state) =>
        cn(
          'inline-flex h-8 min-w-8 touch-manipulation items-center justify-center rounded-lg px-1 py-2 system-sm-medium text-text-tertiary tabular-nums',
          'not-data-disabled:hover:bg-components-button-ghost-bg-hover not-data-disabled:hover:text-text-secondary',
          'data-disabled:cursor-not-allowed data-disabled:text-text-disabled',
          focusRingClassName,
          current && [
            'bg-components-button-tertiary-bg text-components-button-tertiary-text',
            'not-data-disabled:hover:bg-components-button-ghost-bg-hover',
            'data-disabled:bg-components-button-tertiary-bg-disabled data-disabled:text-components-button-tertiary-text-disabled',
          ],
          resolveClassName(className, state),
        )
      }
      onClick={(event) => {
        props.onClick?.(event)

        if (!event.defaultPrevented && !props.disabled) pagination.onPageChange(page)
      }}
    >
      {children ?? page}
    </BaseButton>
  )
}

type PaginationEllipsisProps = useRender.ComponentProps<'span'>

/**
 * A decorative marker for skipped pages, hidden from assistive technology.
 * Renders a `<span>` element.
 */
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
   * Defaults to `labels.perPage` from `Pagination`, or `'Items per page'`.
   */
  label?: React.ReactNode
  /**
   * The accessible name of the page size options.
   * Defaults to `labels.perPage` from `Pagination`, or `'Items per page'`.
   */
  'aria-label'?: string
  /**
   * CSS class applied to the container element.
   */
  className?: string
}

/**
 * A segmented control for choosing how many items to show per page. Works inside or outside
 * `Pagination`.
 * Renders a `<div>` element.
 */
function PaginationPageSize<Value extends number = number>({
  value,
  options,
  onValueChange,
  label,
  'aria-label': ariaLabel,
  className,
}: PaginationPageSizeProps<Value>) {
  const pagination = React.useContext(PaginationContext)
  const resolvedLabel =
    label === undefined ? (pagination?.labels.perPage ?? defaultLabels.perPage) : label
  const hasLabel =
    resolvedLabel !== null &&
    resolvedLabel !== false &&
    resolvedLabel !== undefined &&
    resolvedLabel !== ''
  const resolvedAriaLabel = ariaLabel ?? pagination?.labels.perPage ?? defaultLabels.perPage

  return (
    <div
      className={cn(
        'group/page-size pointer-events-none col-start-3 flex max-w-full min-w-0 items-center justify-end gap-2 justify-self-end',
        className,
      )}
    >
      {hasLabel && (
        <div
          aria-hidden="true"
          className="max-w-36 min-w-0 truncate text-end system-2xs-regular-uppercase text-text-tertiary opacity-0 transition-opacity group-focus-within/page-size:opacity-100 group-hover/page-size:opacity-100 motion-reduce:transition-none"
        >
          {resolvedLabel}
        </div>
      )}
      <SegmentedControl
        value={value}
        aria-label={resolvedAriaLabel}
        className="pointer-events-auto shrink-0"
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

type PaginationSkeletonProps = useRender.ComponentProps<'div'>

/**
 * A loading placeholder that matches the pagination layout, hidden from assistive technology.
 * Renders a `<div>` element.
 */
function PaginationSkeleton({ render, className, ...props }: PaginationSkeletonProps) {
  const defaultProps: useRender.ElementProps<'div'> = {
    'aria-hidden': true,
    className: cn(
      '@container flex w-full min-w-0 items-center justify-between px-6 py-3 select-none',
      className,
    ),
    children: (
      <div className="grid w-full min-w-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 @max-2xl:flex @max-2xl:flex-wrap @max-2xl:justify-between">
        <div className="flex shrink-0 items-center gap-0.5 justify-self-start rounded-[10px] bg-background-section-burn p-0.5">
          <div className="size-7 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
          <div className="h-7 min-w-14 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
          <div className="size-7 animate-pulse rounded-lg bg-state-base-hover motion-reduce:animate-none" />
        </div>
        <div className="col-start-2 flex min-w-0 items-center gap-0.5 justify-self-center @max-2xl:flex-wrap @max-2xl:justify-center">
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
  PaginationSkeletonProps,
}
