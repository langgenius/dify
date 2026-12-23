import type { TagResponse as Tag, TagType } from '@dify/contracts/api/console/tags/types.gen'
import type { SelectPortalProps } from '@langgenius/dify-ui/select'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
} from '@langgenius/dify-ui/select'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { CompactTagFilterTrigger } from './compact-tag-filter-trigger'
import { filterTagOption } from './tag-option'
import { TagSearchContent } from './tag-search-content'

const EMPTY_TAGS: Tag[] = []

type TagFilterProps = {
  iconOnly?: boolean
  type: TagType
  value: string[]
  onChange: (v: string[]) => void
  onOpenTagManagement?: () => void
  portalProps?: SelectPortalProps
  showTagManagement?: boolean
  showLeadingIcon?: boolean
  triggerClassName?: string
}

function useWorkspaceTags(type: TagType) {
  return useQuery(
    consoleQuery.tags.get.queryOptions({
      input: {
        query: {
          type,
        },
      },
    }),
  )
}

export function CompactTagFilter({
  type,
  value,
  onChange,
  container,
}: Pick<TagFilterProps, 'type' | 'value' | 'onChange'> & {
  container?: SelectPortalProps['container']
}) {
  const { t } = useTranslation(['common'])
  const { data: tagList = EMPTY_TAGS } = useWorkspaceTags(type)
  const tagOptions = useMemo(() => tagList.filter((tag) => tag.type === type), [tagList, type])
  const tagItems = useMemo(
    () => tagOptions.map((tag) => ({ value: tag.id, label: tag.name })),
    [tagOptions],
  )
  const names = useMemo(() => new Map(tagOptions.map((tag) => [tag.id, tag.name])), [tagOptions])
  const selectedLabels = value.flatMap((id) => names.get(id) ?? [])
  const placeholder = t(($) => $['tag.placeholder'], { ns: 'common' })
  const searchLabel = t(($) => $['tag.searchTags'], { ns: 'common' })
  const label =
    value.length && selectedLabels.length !== value.length
      ? t(($) => $['dynamicSelect.selected'], { ns: 'common', count: value.length })
      : selectedLabels.join(', ') || placeholder

  return (
    <SelectFilterProvider filter={filterTagOption}>
      <Select<Tag['id'], true>
        multiple
        items={tagItems}
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        <CompactTagFilterTrigger
          selectedLabels={selectedLabels}
          selectedCount={value.length}
          label={label}
          clearLabel={t(($) => $['operation.clear'], { ns: 'common' })}
          onClear={() => onChange([])}
        />
        <SelectPortal container={container}>
          <SelectPositioner align="start" sideOffset={4} alignOffset={-6}>
            <SelectPopup aria-label={placeholder} className="w-60">
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>{t(($) => $['tag.noTag'], { ns: 'common' })}</SelectEmpty>
              <SelectList aria-label={placeholder} className="max-h-112">
                {tagOptions.map((tag) => (
                  <SelectItem<Tag['id']> key={tag.id} value={tag.id} label={tag.name}>
                    <SelectItemText title={tag.name}>{tag.name}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export function TagFilter(props: TagFilterProps) {
  const { data: options = EMPTY_TAGS } = useWorkspaceTags(props.type)
  const tagOptions = useMemo(
    () => options.filter((tag) => tag.type === props.type),
    [options, props.type],
  )
  return <TagFilterControl {...props} options={tagOptions} />
}

export function TagFilterControl({
  options: tagOptions,
  disabled,
  iconOnly = false,
  type,
  value,
  onChange,
  onOpenTagManagement = () => {},
  showTagManagement = true,
  showLeadingIcon = true,
  triggerClassName,
  portalProps,
}: TagFilterProps & { options: readonly Tag[]; disabled?: boolean }) {
  const { t } = useTranslation(['common'])
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)

  const tagById = useMemo(() => new Map(tagOptions.map((tag) => [tag.id, tag])), [tagOptions])
  const tagItems = useMemo(
    () => tagOptions.map((tag) => ({ value: tag.id, label: tag.name })),
    [tagOptions],
  )
  const selectedTags = useMemo(() => {
    return value.flatMap((tagId) => {
      const tag = tagById.get(tagId)
      return tag ? [tag] : []
    })
  }, [tagById, value])

  const firstTagId = value[0]
  const currentTagName = firstTagId ? tagById.get(firstTagId)?.name : undefined
  const placeholderLabel = t(($) => $['tag.placeholder'], { ns: 'common' })
  const selectedCountLabel = t(($) => $['dynamicSelect.selected'], {
    ns: 'common',
    count: value.length,
  })
  const triggerLabel = value.length
    ? selectedTags.length === value.length
      ? selectedTags.map((tag) => tag.name).join(', ')
      : selectedCountLabel
    : placeholderLabel

  return (
    <SelectFilterProvider filter={filterTagOption}>
      <Select<Tag['id'], true>
        disabled={disabled}
        open={open}
        onOpenChange={setOpen}
        items={tagItems}
        multiple
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        <div className="relative">
          <SelectTrigger
            ref={triggerRef}
            aria-label={triggerLabel}
            className={cn(
              'flex h-8 w-full min-w-0 items-center gap-1 rounded-lg border-[0.5px] border-transparent bg-components-input-bg-normal py-0 text-start system-sm-regular whitespace-nowrap select-none',
              iconOnly
                ? 'h-6! w-6! max-w-6! min-w-6! shrink-0 justify-center p-0'
                : 'max-w-60 min-w-28 px-2',
              !!value.length && !iconOnly && 'pe-6 shadow-xs',
              triggerClassName,
            )}
          >
            {iconOnly ? (
              <span
                aria-hidden
                className={cn(
                  'i-ri-price-tag-3-line size-4',
                  value.length ? 'text-text-accent' : 'text-text-tertiary',
                )}
              />
            ) : (
              <span className="flex w-full min-w-0 items-center gap-1">
                {showLeadingIcon ? (
                  <span className="p-px">
                    <span
                      className="i-custom-vender-line-financeAndECommerce-tag-01 size-3.5 text-text-tertiary"
                      aria-hidden="true"
                    />
                  </span>
                ) : null}
                <span className="min-w-0 grow truncate text-[13px] leading-4.5 text-text-tertiary">
                  {value.length ? (currentTagName ?? selectedCountLabel) : placeholderLabel}
                </span>
                {currentTagName && value.length > 1 ? (
                  <span className="shrink-0 text-xs/4.5 font-medium text-text-tertiary">{`+${value.length - 1}`}</span>
                ) : null}
                {!value.length ? (
                  <span className="shrink-0 p-px">
                    <span
                      aria-hidden
                      className="i-ri-arrow-down-s-line size-3.5 text-text-tertiary"
                    />
                  </span>
                ) : null}
              </span>
            )}
          </SelectTrigger>
          {value.length > 0 ? (
            <IconButton
              size="xs"
              disabled={disabled}
              aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
              className="group/clear absolute inset-e-2 top-1/2 -translate-y-1/2"
              onClick={(event) => {
                event.stopPropagation()
                onChange([])
                triggerRef.current?.focus()
              }}
            >
              <span
                aria-hidden="true"
                className="i-custom-vender-solid-general-x-circle size-3.5 text-text-tertiary group-hover/clear:text-text-secondary"
              />
            </IconButton>
          ) : null}
          <SelectPortal {...portalProps}>
            <SelectPositioner>
              <SelectPopup aria-label={triggerLabel} className="w-60">
                <TagSearchContent
                  type={type}
                  items={tagOptions}
                  listLabel={triggerLabel}
                  canBindOrUnbindTags
                  allowCreate={false}
                  onOpenTagManagement={onOpenTagManagement}
                  showTagManagement={showTagManagement}
                  onClose={() => setOpen(false)}
                />
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </div>
      </Select>
    </SelectFilterProvider>
  )
}
