import type { ReactNode, Ref } from 'react'
import type { Emoji, EmojiGroup } from './emoji-data'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteEmpty,
  AutocompleteGroup,
  AutocompleteGroupLabel,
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
import { memo, useDeferredValue, useMemo, useState } from 'react'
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

function EmojiSection({
  label,
  items,
  children,
}: {
  label: ReactNode
  items?: Emoji[]
  children: ReactNode
}) {
  return (
    <AutocompleteGroup items={items} className="mb-2 first:mt-2">
      <AutocompleteGroupLabel className="sticky top-0 z-1 mb-0.5 bg-components-panel-bg px-3.5 py-1 system-xs-medium-uppercase text-text-tertiary">
        {label}
      </AutocompleteGroupLabel>
      {children}
    </AutocompleteGroup>
  )
}

function EmojiRow({ children }: { children: ReactNode }) {
  return (
    <AutocompleteRow className="grid grid-cols-9 gap-px px-3 pb-px">{children}</AutocompleteRow>
  )
}

const EmojiGridRow = memo(
  ({
    items,
    startIndex,
    currentEmoji,
    onValueChange,
  }: {
    items: Emoji[]
    startIndex: number
    currentEmoji?: string
    onValueChange: (emoji: string) => void
  }) => (
    <EmojiRow>
      {items.map((item, column) => (
        <AutocompleteItem
          key={item.emoji}
          index={startIndex + column}
          value={item}
          aria-label={item.label}
          onClick={() => onValueChange(item.emoji)}
          className={cn(
            currentEmoji === item.emoji &&
              'ring-[1.5px] ring-components-option-card-option-selected-border ring-inset',
            'm-0 flex size-8 min-h-0 items-center justify-center rounded-lg p-0 text-2xl leading-none data-highlighted:bg-state-base-hover-alt',
          )}
        >
          <span aria-hidden="true">{item.emoji}</span>
        </AutocompleteItem>
      ))}
    </EmojiRow>
  ),
)

const EmojiGroups = ({
  groups,
  value,
  onValueChange,
}: {
  groups: IndexedGroup[]
  value?: string
  onValueChange: (emoji: string) => void
}) => {
  const rowGroups = useMemo(
    () =>
      groups.map((group) => ({
        ...group,
        rows: Array.from({ length: Math.ceil(group.items.length / columns) }, (_, row) => ({
          items: group.items.slice(row * columns, (row + 1) * columns),
          startIndex: group.startIndex + row * columns,
        })),
      })),
    [groups],
  )
  return rowGroups.map((group) => (
    <EmojiSection key={group.id} items={group.items} label={group.label}>
      {group.rows.map((row) => (
        <EmojiGridRow
          key={row.startIndex}
          items={row.items}
          startIndex={row.startIndex}
          currentEmoji={row.items.some((item) => item.emoji === value) ? value : undefined}
          onValueChange={onValueChange}
        />
      ))}
    </EmojiSection>
  ))
}

function EmojiRowsSkeleton({ count }: { count: number }) {
  return Array.from({ length: Math.ceil(count / columns) }, (_, row) => (
    <EmojiRow key={row}>
      {Array.from({ length: Math.min(columns, count - row * columns) }, (_, column) => (
        <div key={column} className="flex size-8 items-center justify-center">
          <Skeleton className="size-6 rounded-full" />
        </div>
      ))}
    </EmojiRow>
  ))
}

/** Recent and recommended emojis are stored outside the catalog, so their sections can already take their size. */
function EmojiGroupsSkeleton({ recentCount }: { recentCount: number }) {
  const { t } = useTranslation(['app'])
  return (
    <div aria-hidden="true">
      {recentCount > 0 && (
        <EmojiSection label={t(($) => $['iconPicker.recent'], { ns: 'app' })}>
          <EmojiRowsSkeleton count={recentCount} />
        </EmojiSection>
      )}
      <EmojiSection label={t(($) => $['iconPicker.recommend'], { ns: 'app' })}>
        <EmojiRowsSkeleton count={recommendedEmojis.length} />
      </EmojiSection>
      <EmojiSection label={<SkeletonText className="w-28" />}>
        <EmojiRowsSkeleton count={columns * 6} />
      </EmojiSection>
    </div>
  )
}

/** Search is transient; choosing a candidate changes the caller's value, never the query. */
export const EmojiPicker = ({ value, onValueChange, className, ref }: EmojiPickerProps) => {
  const { t } = useTranslation(['app', 'common'])
  const [search, setSearch] = useState('')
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
      autoHighlight
      items={groups}
      value={search}
      onValueChange={(next, details) => {
        if (details.reason !== 'item-press') setSearch(next)
      }}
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
        <AutocompleteList
          aria-label={t(($) => $['iconPicker.emoji'], { ns: 'app' })}
          className="max-h-none min-h-0 flex-1 scroll-py-8 p-0"
        >
          {catalog.isPending ? (
            <EmojiGroupsSkeleton recentCount={recent.length} />
          ) : (
            <EmojiGroups groups={filteredGroups} value={value} onValueChange={onValueChange} />
          )}
        </AutocompleteList>
      </div>
    </Autocomplete>
  )
}
