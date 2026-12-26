import type { ComponentProps, ReactNode, Ref, RefObject } from 'react'
import type { Emoji, EmojiGroup } from './emoji-data'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteEmpty,
  AutocompleteGroup,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteList,
  AutocompleteRow,
  AutocompleteStatus,
} from '@langgenius/dify-ui/autocomplete'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery } from '@tanstack/react-query'
import {
  defaultRangeExtractor,
  measureElement,
  observeElementOffset,
  useVirtualizer,
} from '@tanstack/react-virtual'
import { memo, useCallback, useDeferredValue, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { emojiCatalogOptions } from './emoji-data'
import { recommendedEmojis } from './emoji-styles'
import { useRecentEmojisValue } from './recent-emojis'

export type EmojiPickerProps = {
  ref?: Ref<HTMLInputElement>
  value?: string
  onValueChange: (emoji: string) => void
  className?: string
}

const columns = 9
const emptyGroups: EmojiGroup[] = []
const itemToString = (item: Emoji) => item.label

type IndexedGroup = EmojiGroup & { startIndex: number }

type VirtualRow =
  | { type: 'label'; key: string }
  | { type: 'emojis'; key: string; items: Emoji[]; startIndex: number; rowIndex: number }

// Estimates at the default root font size; mounted rows are measured.
const labelHeight = 34
const rowHeight = 33

function EmojiGroupLabel({
  top,
  children,
  ...props
}: {
  ref?: Ref<HTMLDivElement>
  'data-index'?: number
  top?: number
  children: ReactNode
}) {
  return (
    <div
      {...props}
      aria-hidden="true"
      className={cn(
        'px-3.5 pt-3 pb-1.5 system-xs-medium-uppercase text-text-tertiary',
        top !== undefined && 'absolute inset-x-0',
      )}
      style={{ top }}
    >
      {children}
    </div>
  )
}

const EmojiGridRow = memo(
  ({
    ref,
    index,
    items,
    startIndex,
    rowIndex,
    top,
    currentEmoji,
    onItemPointerLeave,
    onValueChange,
  }: {
    ref: Ref<HTMLDivElement>
    index: number
    items: Emoji[]
    startIndex: number
    rowIndex: number
    top: number
    currentEmoji?: string
    onItemPointerLeave: ComponentProps<typeof AutocompleteItem>['onPointerLeave']
    onValueChange: (emoji: string) => void
  }) => (
    <AutocompleteRow
      ref={ref}
      data-index={index}
      aria-rowindex={rowIndex}
      className="absolute inset-x-0 grid grid-cols-9 gap-px px-3 pb-px"
      style={{ top }}
    >
      {items.map((item, column) => (
        <AutocompleteItem
          key={item.emoji}
          index={startIndex + column}
          value={item}
          aria-label={item.label}
          onClick={() => onValueChange(item.emoji)}
          onPointerLeave={onItemPointerLeave}
          className={cn(
            currentEmoji === item.emoji &&
              'ring-[1.5px] ring-components-option-card-option-selected-border ring-inset',
            'm-0 flex size-8 min-h-0 items-center justify-center rounded-lg p-0 text-2xl leading-none data-highlighted:bg-state-base-hover-alt',
          )}
        >
          <span aria-hidden="true">{item.emoji}</span>
        </AutocompleteItem>
      ))}
    </AutocompleteRow>
  ),
)

function EmojiList({
  ref,
  groups,
  highlightedIndex,
  value,
  onValueChange,
  skeleton,
}: {
  ref: RefObject<HTMLDivElement | null>
  groups: IndexedGroup[]
  highlightedIndex: number
  value?: string
  onValueChange: (emoji: string) => void
  /** Shown in place of the groups while the catalog loads. */
  skeleton?: ReactNode
}) {
  const { t } = useTranslation(['app'])
  const { rows, sections, rowCount } = useMemo(() => {
    const rows: VirtualRow[] = []
    let rowCount = 0
    const sections = groups.map((group) => {
      const start = rows.length
      rows.push({ type: 'label', key: `label-${group.id}` })
      for (let offset = 0; offset < group.items.length; offset += columns) {
        rowCount += 1
        rows.push({
          type: 'emojis',
          key: `emojis-${group.startIndex + offset}`,
          items: group.items.slice(offset, offset + columns),
          startIndex: group.startIndex + offset,
          rowIndex: rowCount,
        })
      }
      return { id: group.id, label: group.label, start, end: rows.length }
    })
    return { rows, sections, rowCount }
  }, [groups])
  const highlightedRow = rows.findIndex(
    (row) =>
      row.type === 'emojis' &&
      highlightedIndex >= row.startIndex &&
      highlightedIndex < row.startIndex + row.items.length,
  )
  const getItemKey = useCallback((index: number) => rows[index]!.key, [rows])
  // oxlint-disable-next-line react/incompatible-library -- @tanstack/react-virtual useVirtualizer returns non-memoizable functions; React Compiler safely opts out here.
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => ref.current,
    estimateSize: (index) => (rows[index]?.type === 'label' ? labelHeight : rowHeight),
    getItemKey,
    // A hidden tab panel has no layout, so sizes and the scroll offset read as zero. Keep the last
    // known ones: showing the panel again restores them without a scroll event.
    measureElement: (element, entry, instance) =>
      measureElement(element, entry, instance) ||
      instance.measurementsCache[instance.indexFromElement(element)]!.size,
    observeElementOffset: (instance, onChange) =>
      observeElementOffset(instance, (offset, isScrolling) =>
        onChange(
          instance.scrollElement?.offsetHeight ? offset : (instance.scrollOffset ?? 0),
          isScrolling,
        ),
      ),
    overscan: 3,
    paddingEnd: 8,
    // Arrow keys and Enter act on mounted cells, so the highlighted row stays mounted with the rows
    // around it. Two entries on each side reach the next emoji row across a group label.
    rangeExtractor: (range) => {
      const indexes = new Set(defaultRangeExtractor(range))
      if (highlightedRow !== -1) {
        const last = Math.min(highlightedRow + 2, range.count - 1)
        for (let index = Math.max(highlightedRow - 2, 0); index <= last; index++) indexes.add(index)
      }
      return [...indexes].sort((a, b) => a - b)
    },
  })
  const virtualRows = virtualizer.getVirtualItems()
  const pointerRef = useRef({ x: 0, y: 0 })
  // A fast scroll moves rows that are not mounted yet under a still pointer. The pointer has not left
  // the list, so the highlight stays.
  const handleItemPointerLeave = useCallback<
    NonNullable<ComponentProps<typeof AutocompleteItem>['onPointerLeave']>
  >(
    (event) => {
      const { clientX, clientY, relatedTarget } = event
      const moved = clientX !== pointerRef.current.x || clientY !== pointerRef.current.y
      if (!moved && relatedTarget instanceof Node && ref.current?.contains(relatedTarget))
        event.preventBaseUIHandler()
    },
    [ref],
  )

  return (
    <AutocompleteList
      ref={ref}
      aria-label={t(($) => $['iconPicker.emoji'], { ns: 'app' })}
      aria-rowcount={skeleton ? undefined : rowCount}
      onPointerMove={(event) => {
        pointerRef.current = { x: event.clientX, y: event.clientY }
      }}
      className="max-h-none min-h-0 flex-1 scroll-py-8 p-0"
    >
      {skeleton ?? (
        <div
          role="presentation"
          className="relative"
          style={{ height: rows.length ? virtualizer.getTotalSize() : 0 }}
        >
          {sections.map((section) => {
            const sectionRows = virtualRows.filter(
              ({ index }) => index >= section.start && index < section.end,
            )
            if (!sectionRows.length) return null
            return (
              <AutocompleteGroup key={section.id} aria-label={section.label}>
                {sectionRows.map(({ index, key, start }) => {
                  const row = rows[index]!
                  return row.type === 'label' ? (
                    <EmojiGroupLabel
                      key={key}
                      ref={virtualizer.measureElement}
                      data-index={index}
                      top={start}
                    >
                      {section.label}
                    </EmojiGroupLabel>
                  ) : (
                    <EmojiGridRow
                      key={key}
                      ref={virtualizer.measureElement}
                      index={index}
                      items={row.items}
                      startIndex={row.startIndex}
                      rowIndex={row.rowIndex}
                      top={start}
                      currentEmoji={
                        row.items.some((item) => item.emoji === value) ? value : undefined
                      }
                      onItemPointerLeave={handleItemPointerLeave}
                      onValueChange={onValueChange}
                    />
                  )
                })}
              </AutocompleteGroup>
            )
          })}
        </div>
      )}
    </AutocompleteList>
  )
}

function EmojiRowsSkeleton({ count }: { count: number }) {
  return Array.from({ length: Math.ceil(count / columns) }, (_, row) => (
    <div key={row} className="grid grid-cols-9 gap-px px-3 pb-px">
      {Array.from({ length: Math.min(columns, count - row * columns) }, (_, column) => (
        <div key={column} className="flex size-8 items-center justify-center">
          <Skeleton className="size-6 rounded-full" />
        </div>
      ))}
    </div>
  ))
}

/** Recent and recommended emojis are stored outside the catalog, so their sections can already take their size. */
function EmojiGroupsSkeleton({ recentCount }: { recentCount: number }) {
  const { t } = useTranslation(['app'])
  return (
    <div aria-hidden="true">
      {recentCount > 0 && (
        <div>
          <EmojiGroupLabel>{t(($) => $['iconPicker.recent'], { ns: 'app' })}</EmojiGroupLabel>
          <EmojiRowsSkeleton count={recentCount} />
        </div>
      )}
      <div>
        <EmojiGroupLabel>{t(($) => $['iconPicker.recommend'], { ns: 'app' })}</EmojiGroupLabel>
        <EmojiRowsSkeleton count={recommendedEmojis.length} />
      </div>
      <div>
        <EmojiGroupLabel>
          <SkeletonText className="w-28" />
        </EmojiGroupLabel>
        <EmojiRowsSkeleton count={columns * 6} />
      </div>
    </div>
  )
}

/** Search is transient; choosing a candidate changes the caller's value, never the query. */
export const EmojiPicker = ({ value, onValueChange, className, ref }: EmojiPickerProps) => {
  const { t } = useTranslation(['app', 'common'])
  const listRef = useRef<HTMLDivElement>(null)
  const [search, setSearch] = useState('')
  const [highlightedIndex, setHighlightedIndex] = useState(-1)
  const deferredSearch = useDeferredValue(search)
  const recent = useRecentEmojisValue()
  const catalog = useQuery(emojiCatalogOptions)
  const categories = catalog.data ?? emptyGroups
  const groups = useMemo(() => {
    const byEmoji = new Map(
      categories.flatMap((group) => group.items.map((item) => [item.emoji, item] as const)),
    )
    const toItems = (values: string[]) =>
      values.flatMap((emoji) => {
        const item = byEmoji.get(emoji)
        return item ? [{ ...item }] : []
      })
    return [
      {
        id: 'recent',
        label: t(($) => $['iconPicker.recent'], { ns: 'app' }),
        items: toItems(recent),
      },
      {
        id: 'recommended',
        label: t(($) => $['iconPicker.recommend'], { ns: 'app' }),
        items: toItems(recommendedEmojis),
      },
      ...categories,
    ].filter((group) => group.items.length)
  }, [categories, recent, t])
  const searchIndex = useMemo(
    () =>
      new Map(
        categories.flatMap((group) =>
          group.items.map(
            (item) =>
              [
                item.emoji,
                `${item.emoji} ${item.label} ${item.tags?.join(' ') ?? ''}`.toLocaleLowerCase('en'),
              ] as const,
          ),
        ),
      ),
    [categories],
  )
  const filteredGroups = useMemo(() => {
    const query = deferredSearch.trim().toLocaleLowerCase('en')
    const filtered = query
      ? categories
          .map((group) => ({
            ...group,
            items: group.items.filter((item) => searchIndex.get(item.emoji)?.includes(query)),
          }))
          .filter((group) => group.items.length)
      : groups
    let startIndex = 0
    return filtered.map((group) => {
      const result = { ...group, startIndex }
      startIndex += group.items.length
      return result
    })
  }, [categories, deferredSearch, groups, searchIndex])

  return (
    <Autocomplete
      inline
      open
      grid
      virtualized
      autoHighlight
      items={groups}
      value={search}
      onValueChange={(next, details) => {
        if (details.reason === 'item-press') return
        setSearch(next)
        listRef.current?.scrollTo({ top: 0 })
      }}
      onItemHighlighted={(_, { index }) => setHighlightedIndex(index)}
      filteredItems={filteredGroups}
      filter={null}
      itemToStringValue={itemToString}
    >
      <div className={cn('flex min-h-0 flex-1 flex-col', className)}>
        <div className="shrink-0 border-b border-divider-subtle px-3 pb-2">
          <AutocompleteInputGroup>
            <span
              className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
              aria-hidden="true"
            />
            <AutocompleteInput
              ref={ref}
              aria-label={t(($) => $['iconPicker.search'], { ns: 'app' })}
              placeholder={t(($) => $['iconPicker.search'], { ns: 'app' })}
            />
            <AutocompleteClear aria-label={t(($) => $['iconPicker.clearSearch'], { ns: 'app' })} />
          </AutocompleteInputGroup>
        </div>
        <output className="sr-only">
          {value
            ? t(($) => $['iconPicker.currentEmoji'], {
                ns: 'app',
                emoji:
                  categories.flatMap((group) => group.items).find((item) => item.emoji === value)
                    ?.label ?? value,
              })
            : null}
        </output>
        <AutocompleteStatus className="sr-only">
          {catalog.isPending
            ? t(($) => $.loading, { ns: 'common' })
            : catalog.isError
              ? t(($) => $.error, { ns: 'common' })
              : null}
        </AutocompleteStatus>
        {catalog.isError && (
          <div className="p-3">
            <p>{t(($) => $.error, { ns: 'common' })}</p>
            <Button onClick={() => void catalog.refetch()}>
              {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
            </Button>
          </div>
        )}
        {!catalog.isPending && !catalog.isError && (
          <AutocompleteEmpty className="p-3 text-text-tertiary">
            {t(($) => $.noData, { ns: 'common' })}
          </AutocompleteEmpty>
        )}
        <EmojiList
          ref={listRef}
          groups={filteredGroups}
          highlightedIndex={highlightedIndex}
          value={value}
          onValueChange={onValueChange}
          skeleton={
            catalog.isPending ? <EmojiGroupsSkeleton recentCount={recent.length} /> : undefined
          }
        />
      </div>
    </Autocomplete>
  )
}
